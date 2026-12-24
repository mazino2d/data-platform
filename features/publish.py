"""
Publishes the feature groups of a project to the environment's Feast registry
(gs://<GCP_PROJECT_ID>-feast-registry/registry.db), after `features.verify`: one
feature view per group version on its dbt features table, so Feast and caketool find
the groups in one place. Reads the relations from dbt's manifest (run `dbt parse` for
the target first) and refuses a group whose dbt model was generated from another
definition. Publishing the same definition again only refreshes the Feast objects.

Usage:
    python -m features.publish <project> [--registry PATH]
"""

import argparse
import json
import os
import sys
from pathlib import Path

import yaml
from caketool.core import FeatureGroup
from caketool.data.dbt import dbt_relation
from caketool.features import FeastCatalog
from caketool.features.dbt_export import model_name
from caketool.features.dbt_layers import model_group

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "dbt" / "target" / "manifest.json"
LOCATION = "asia-southeast1"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("project")
    parser.add_argument("--registry", help="Registry path (default: the environment's bucket).")
    args = parser.parse_args(argv)
    project_id = os.getenv("GCP_PROJECT_ID", "dataplatform-as-se1-prd")
    registry = args.registry or f"gs://{project_id}-feast-registry/registry.db"
    manifest = json.loads(MANIFEST.read_text())
    for path in sorted((ROOT / "features" / args.project).glob("*.yml")):
        group = FeatureGroup.model_validate(yaml.safe_load(path.read_text()))
        name = model_name(group)
        built = model_group(manifest, name)
        if built is None or built.hash != group.hash:
            print(f"{group.ref}: dbt model {name} is missing or was generated from another definition; run make features")
            return 1
        relation = dbt_relation(manifest, name)
        catalog = FeastCatalog(
            uri=registry,
            project=args.project,
            table=relation.rsplit(".", 1)[0] + ".{model}",
            offline_store={"type": "bigquery", "project_id": project_id, "location": LOCATION},
        )
        catalog.publish(group)
        print(f"{group.ref} -> {registry} (feature view {name} on {relation}, hash {group.hash[:12]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
