"""
Exports the feature groups in features/<project>/*.yml to dbt models in
dbt/models/<project>/features/ with caketool. The models are generated: change the
group (a new version unless only owner or description change) and export again.

Usage:
    python -m features.export            write the models
    python -m features.export --check    fail if a model differs from its group
"""

import sys
from pathlib import Path

import yaml
from caketool.core import FeatureGroup
from caketool.features import export_dbt_model

ROOT = Path(__file__).resolve().parent.parent
# Entities active in this window before a snapshot get a row: the window of the
# longest features, and of the churn labels' spine.
LOOKBACK = "90d"


def models():
    for path in sorted((ROOT / "features").glob("*/*.yml")):
        group = FeatureGroup.model_validate(yaml.safe_load(path.read_text()))
        yield ROOT / "dbt" / "models" / path.parent.name / "features", export_dbt_model(group, lookback=LOOKBACK)


def main(check=False):
    stale = []
    expected = set()
    for directory, model in models():
        for suffix, text in ((".sql", model.sql), (".yml", model.yml)):
            path = directory / f"{model.name}{suffix}"
            expected.add(path)
            if check:
                if not path.exists() or path.read_text() != text:
                    stale.append(path)
            else:
                directory.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
                print(f"wrote {path.relative_to(ROOT)}")
    extra = [p for p in ROOT.glob("dbt/models/*/features/*") if p not in expected]
    if extra:
        print("not generated from a group (remove them or add the group):", *extra, sep="\n  ")
        return 1
    if stale:
        print("out of date, run `make features`:", *(p.relative_to(ROOT) for p in stale), sep="\n  ")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(check="--check" in sys.argv[1:]))
