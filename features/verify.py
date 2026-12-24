"""
Recomputes a sample of each feature model of a project with caketool, from the same
tables, and fails on any difference: the dbt model and training agree. Reads the
relations from dbt's manifest (run `dbt parse` or a build for the target first); the
recomputation runs in BigQuery, with a temporary table in the model's dataset.

Usage:
    python -m features.verify <project> [--sample N] [--snapshot-date YYYY-MM-DD] [--engine pandas]
"""

import argparse
import json
import os
import sys
from pathlib import Path

import yaml
from caketool.core import FeatureGroup
from caketool.core.config import ConnectionConfig
from caketool.data.bigquery import to_frame
from caketool.data.dbt import dbt_relation
from caketool.features.dbt_export import model_name, snapshot_sql, verify_snapshot
from caketool.features.dbt_layers import model_approximate
from google.cloud import bigquery

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "dbt" / "target" / "manifest.json"
LOCATION = "asia-southeast1"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("project")
    parser.add_argument("--sample", type=int, default=1000)
    parser.add_argument("--snapshot-date")
    # pandas reads the groups' whole tables: an independent check, for small datasets
    parser.add_argument("--engine", choices=["bigquery", "pandas"], default="bigquery")
    args = parser.parse_args(argv)
    project_id = os.getenv("GCP_PROJECT_ID", "dataplatform-as-se1-prd")
    manifest = json.loads(MANIFEST.read_text())
    client = bigquery.Client(project=project_id, location=LOCATION)
    failed = False
    for path in sorted((ROOT / "features" / args.project).glob("*.yml")):
        group = FeatureGroup.model_validate(yaml.safe_load(path.read_text()))
        group = group.model_copy(
            update={
                "tables": {
                    name: table.model_copy(
                        update={
                            "source": table.source.model_copy(
                                update={"options": {"manifest": str(MANIFEST)}, "connection": "verify"}
                            )
                        }
                    )
                    for name, table in group.tables.items()
                }
            }
        )
        relation = dbt_relation(manifest, model_name(group))
        dataset = relation.rsplit(".", 1)[0].split(".", 1)[1]
        rows = to_frame(client.query(snapshot_sql(relation, group.entity, args.sample, args.snapshot_date)))
        connections = {
            "verify": ConnectionConfig(
                type="bigquery", options={"project": project_id, "location": LOCATION, "scratch_dataset": dataset}
            )
        }
        report = verify_snapshot(
            group,
            rows,
            connections=connections,
            engine=args.engine,
            connection="verify",
            approximate=model_approximate(manifest, model_name(group)),
        )
        bad = {name: n for name, n in report.mismatches.items() if n}
        status = "ok" if report.ok else "FAILED"
        print(f"{group.ref} {relation} snapshot={report.snapshot_date or '-'} rows={report.rows}: {status}")
        for name, n in bad.items():
            print(f"  {name}: {n} rows differ")
        for example in report.examples:
            print(f"    {example}")
        failed |= not report.ok
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
