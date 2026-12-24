# data-platform

The data pipeline for mazino2d projects: every project's data is loaded into one BigQuery
warehouse, modelled with dbt and scheduled from YAML DAG configs. Projects: SimSplit (the
sim-split app) and Hacker News (BigQuery's public dataset, the data for the
[caketool feature store demo](https://github.com/mazino2d/caketool/issues/58)).

## Stack

| Layer | Tool | Role |
|---|---|---|
| Ingestion | [dlt](https://dlthub.com) | Load raw data from a backend into BigQuery |
| Warehouse | [BigQuery](https://cloud.google.com/bigquery) | Projects `dataplatform-as-se1-dev` and `dataplatform-as-se1-prd`, location `asia-southeast1` |
| Transformation | [dbt](https://www.getdbt.com) | Build and test data models in layers |
| Orchestration | YAML DAGs → GitHub Actions | `dag/dags/` rendered into scheduled workflows (any orchestrator can read the same YAML) |

The GCP projects, the Workload Identity Federation for this repo's workflows and the
`dev` and `prd` GitHub Environments are managed in
[everything-as-code](https://github.com/mazino2d/everything-as-code)
(`terraform/gcp/dataplatform-as-se1-{dev,prd}`, `terraform/github`).

---

## Environments and release

| | dev | prd |
|---|---|---|
| BigQuery project | `dataplatform-as-se1-dev` | `dataplatform-as-se1-prd` |
| sim-split Firestore | `simsplit-as-se1-dev` | `simsplit-as-se1-prd` |
| sim-split telemetry | dev builds, via the dev endpoint | released builds |
| Fake data (`fake-` IDs) | `simsplit_fake_ingestion`, daily | never: `dlt/pipeline.py` refuses |
| Hacker News | last 30 days reloaded daily, backfilled from 2025-06 | same |
| Code it runs | `main` | the latest `vYYYY.M.D` tag |
| Dashboard | `data-platform-dashboard-dev.pages.dev` | `data-platform-dashboard.pages.dev` |

Each is a GitHub Environment with the same variable names (`GCP_PROJECT_ID`,
`GCP_WORKLOAD_IDENTITY_PROVIDER`, `GCP_SERVICE_ACCOUNT`, `SIMSPLIT_FIREBASE_PROJECT`,
`DASHBOARD_PROJECT`), and every job checks that they name its own projects.

```
feature branch ──PR──► CI (dev env): dlt + dbt build into ci_<run>_* in the dev project, dropped after
      │
      ▼ squash-merge
main ──push──► DAG workflows run in dev ──► dev dashboard
      │        check the models and charts on dev and fake data
      ▼ git tag vYYYY.M.D && git push origin vYYYY.M.D
tag  ──push──► DAG workflows run in prd from the tag ──► prd dashboard
```

The daily schedule runs both: dev from `main`, prd from the latest release tag. So a
merge never reaches prd until it is tagged. To roll back prd, delete the bad tag, or tag
the last good commit again with a newer version, then run the DAG workflow with
`environment: prd`.

Fake data rebuilds the same world from a fixed start date (`START` in
`dlt/sources/simsplit_fake.py`) up to yesterday on every run, so runs are idempotent and
each day only adds that day's rows. To clear it, delete the rows whose ID starts with
`fake-` from `simsplit_raw`.

---

## Datasets

Each project and layer gets its own dataset, named by `dbt/macros/generate_schema_name.sql`:

| Target | Dataset | Example |
|---|---|---|
| `prod` (scheduled DAGs, in each environment's project) | `<project>_<layer>` | `simsplit_staging` |
| `ci` (pull requests) | `ci_<run>_<project>_<layer>`, dropped after the run | `ci_123_1_simsplit_staging` |
| `dev` (local) | `dev_<user>_<project>_<layer>` | `dev_alice_simsplit_staging` |

dlt writes raw data to `<project>_raw` with the same prefixes (`dlt/pipeline.py`).

sim-split's layers are `simsplit_staging`, `simsplit_marts` (core), `simsplit_metrics`
(aggregates for the dashboard) and `simsplit_crm`. `simsplit_crm` holds only
`user_traits`, the traits sim-split's notification service selects audiences on (R-9):
no names, emails, amounts or free text, with the dbt contract enforced. Terraform in
everything-as-code creates the dataset in each environment's project and grants it to
sim-split's crm service account; the `simsplit_crm` DAG task (after `simsplit_core`) only
writes the table into it.

Hacker News's layers are `hacker_news_staging` (`stg_hn_items`) and `hacker_news_marts`
(`hn_churn_labels`: users active in the 90 days before each Monday, labelled by whether they
post in the next 14 days). dlt copies `bigquery-public-data.hacker_news.full`, which is in the
US, into `hacker_news_raw` (BigQuery cannot query across regions), without the free text. The
public data arrives in batches about two weeks late and scores keep changing, so every run
reloads the last 30 days; pull requests and local runs load only the last 14 days.

`hacker_news_features` holds the feature groups of the caketool feature store demo
(mazino2d/caketool#58): one table per group version (`hn_activity_v1`, `hn_engagement_v1`),
one row per user and `snapshot_date`, with the features as of 00:00 UTC of that day. The
groups are defined in `features/hacker_news/*.yml`; `make features` generates their dbt
models with caketool (never edit them by hand; CI fails if they drift from the groups). The
`hacker_news_features` DAG task builds the day's snapshot in two layers: `<group>_partials_v1`
(per user and day, rebuilding only the last 45 days, as late or rescored items arrive) and
`<group>_v1`, which adds up the partials of each window (one partition per `snapshot_date`;
backfill with `--vars '{snapshot_from: 2026-01-01, snapshot_to: 2026-01-31}'`, and
`--full-refresh` the partials after a reload older than 45 days). Then
`hacker_news_features_verify` recomputes 1,000 users with caketool and fails on any
difference; CI does the same on 200 users after its build. Finally
`hacker_news_features_publish` publishes the verified groups to the environment's Feast
registry, `gs://dataplatform-as-se1-<env>-feast-registry/registry.db` (Feast project
`hacker_news`): one feature view per group version on its table, readable with caketool's
`feast` catalog or Feast's `get_historical_features`.

---

## SimSplit

```
sim-split Firestore (simsplit-as-se1-{dev,prd})
    │
    ▼  dlt — daily at 05:00 UTC
simsplit_raw
    │   ├── users                                  (replace — never snapshotted)
    │   ├── groups, members, expenses, settlements (merge, incremental on updatedAt)
    │   ├── activity                               (merge, incremental on syncedAt)
    │   └── error_reports, usage_events, crm_sends (written by sim-split's services)
    │
    ▼  dbt build
simsplit_staging  → clean 1:1 views
simsplit_marts    → dim_user, dim_group, fct_expenses, fct_settlements, fct_usage_events,
                    fct_error_reports, fct_crm_sends
simsplit_metrics  → aggregates for the Evidence dashboard (no uid, name or email)
simsplit_crm      → user_traits, for sim-split's notification audiences
```

Firestore's `updatedAt` is set by the server (`FieldValue.serverTimestamp()`, enforced by
sim-split's security rules), so it only moves forward and is safe as the incremental cursor.

In dev, `simsplit_fake_ingestion` adds fake data (IDs prefixed `fake-`) after the
Firestore copy, so the dashboard has data to show.

Every model carries the project tag (`simsplit`) and its layer tag (`staging`, `core`,
`metrics`, `crm`); the DAG configs select on both.

```bash
make ingest       # SOURCE=simsplit by default
make build        # full build + tests (dev datasets)
make freshness    # check source SLA (warn >12h, error >24h)
make docs         # generate + serve lineage graph
```

---

## Orchestration — `dag/`

One YAML file per task in `dag/dags/<project>/`:

```yaml
name: simsplit_staging
description: "Clean the Firestore copy and the telemetry tables into staging views."
dbt_command: build                       # or `command: <shell command>`
dbt_selector: "tag:simsplit,tag:staging"
trigger:
  type: upstream                         # or `cron` with `cron_schedule` (UTC)
  depends_on: simsplit_raw_ingestion
retry:
  max_retries: 2
  retry_delay_minutes: 5
```

The configs say nothing about the orchestrator:

- `dag/config.py` loads and validates them and groups each cron task with everything
  downstream of it into a pipeline.
- `dag/run.py <task>` runs one task with its retries.
- `dag/render.py` writes one GitHub Actions workflow per pipeline,
  `.github/workflows/dag-<root task>.yml`, where each task is a job calling
  `dag-task.yml` and upstream triggers become `needs`. Each task is rendered once per
  environment it runs in (`environments:`, default `[dev, prd]`); a `plan` job picks
  the environments and the ref (see [Environments and release](#environments-and-release)).
  `depends_on` can list several tasks; one missing from an environment is skipped over.

```bash
make dags                    # re-render the workflows after editing dag/dags/
make features                # regenerate feature models after editing features/
python -m dag.render --check # what CI runs
```

Moving to another orchestrator means writing another renderer; the YAML stays.

SimSplit runs daily at 05:00 UTC:
`raw_ingestion → fake_ingestion (dev only) → staging → core → metrics, crm`.

---

## Project Structure

```
data-platform/
├── Makefile
├── pyproject.toml
├── mkdocs.yml                      # blog + dbt docs site
├── dlt/
│   ├── sources/simsplit.py         # sim-split's Firestore
│   ├── sources/simsplit_fake.py    # fake sim-split data (dev only)
│   └── pipeline.py                 # python dlt/pipeline.py <source>
├── dbt/
│   ├── dbt_project.yml             # per-project datasets, tags, materializations
│   ├── profiles.yml                # BigQuery: dev / ci / prod
│   ├── macros/                     # generate_schema_name
│   └── models/simsplit/            # staging, marts/{core,metrics,crm}
├── dag/
│   ├── dags/simsplit/              # one YAML per task
│   ├── config.py · run.py · render.py
├── evidence/                       # the dashboard
├── scripts/drop_datasets.py        # CI cleanup of ci_* datasets
└── .github/workflows/
    ├── ci.yml · docs.yml
    ├── dag-task.yml                # runs one task (reusable)
    └── dag-*.yml                   # generated, one per pipeline
```

---

## Quickstart

### Prerequisites

- Python 3.11+
- `gcloud` with access to the `dataplatform-as-se1-dev` project (local runs belong in dev)

### Setup

```bash
make install
cp .env.example .env
gcloud auth application-default login
cd dbt && dbt deps --profiles-dir . && cd ..
pre-commit install
```

### Run the pipeline into your dev datasets

```bash
make pipeline     # ingest → build
make freshness
make docs
python scripts/drop_datasets.py dev_$USER_   # clean up when done
```

---

## Code Quality

```bash
make lint         # SQLFluff: lint all SQL models
make fix          # SQLFluff: auto-fix style issues
```

SQLFluff config: `.sqlfluff` (dialect: BigQuery, templater: jinja with dbt builtins, so no
warehouse connection is needed).

---

## Documentation

```bash
make blog         # serve MkDocs documentation site locally
```
