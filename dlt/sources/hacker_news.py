"""
Hacker News dlt source: copies items from BigQuery's public dataset
(bigquery-public-data.hacker_news.full, in the US) into the warehouse
(asia-southeast1), since BigQuery cannot query across regions. Data for the
feature store demo (mazino2d/caketool#58).

Table items (merge on id), partitioned by day of `timestamp`, clustered by `by`:
stories, comments, jobs and polls with their author, time, score, comment count
and parent. Free text (`text`) is not copied: no feature reads it.

The public dataset arrives in batches about two weeks late, and an item's score
and comment count keep changing after it is posted, so every run reloads the
last RELOAD_DAYS days before the newest item already loaded (merged on id).

- prod (the DAG): the first run backfills from BACKFILL_START, month by month.
- ci and dev: only the last HACKER_NEWS_RECENT_DAYS (default 14) days of the
  public data, so pull requests stay fast and cheap.

The query jobs run in the US and are billed to GCP_PROJECT_ID; rows come back
through the REST API as Arrow (the service account has bigquery.jobUser, not
the Storage Read API).
"""

import os
from datetime import datetime, timedelta, timezone

import dlt
from dlt.destinations.adapters import bigquery_adapter
from google.cloud import bigquery

SOURCE_TABLE = "bigquery-public-data.hacker_news.full"
BACKFILL_START = datetime(2025, 6, 1, tzinfo=timezone.utc)
RELOAD_DAYS = 30

COLUMNS = ["id", "type", "by", "timestamp", "score", "descendants", "parent", "dead", "deleted", "title", "url"]


def _client():
    return bigquery.Client(project=os.getenv("GCP_PROJECT_ID", "dataplatform-as-se1-prd"))


def _query(client, sql, **params):
    config = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter(k, "TIMESTAMP", v) for k, v in params.items()]
    )
    return client.query(sql, job_config=config, location="US")


def _newest(client):
    rows = _query(client, f"SELECT MAX(`timestamp`) AS newest FROM `{SOURCE_TABLE}`").result()
    return next(iter(rows)).newest


def _months(start, end):
    """[start, end) cut at month boundaries."""
    while start < end:
        nxt = (start.replace(day=1) + timedelta(days=32)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        yield start, min(nxt, end)
        start = nxt


def _start(client, state):
    if os.getenv("DBT_TARGET", "dev") != "prod":
        days = int(os.getenv("HACKER_NEWS_RECENT_DAYS", "14"))
        return _newest(client) - timedelta(days=days)
    loaded = state.get("newest")
    if loaded is None:
        return BACKFILL_START
    return datetime.fromisoformat(loaded) - timedelta(days=RELOAD_DAYS)


@dlt.source(name="hacker_news")
def hacker_news():
    client = _client()

    @dlt.resource(
        name="items",
        write_disposition="merge",
        primary_key="id",
        columns={
            "id": {"data_type": "bigint", "nullable": False},
            "type": {"data_type": "text"},
            "by": {"data_type": "text"},
            "timestamp": {"data_type": "timestamp", "nullable": False},
            "score": {"data_type": "bigint"},
            "descendants": {"data_type": "bigint"},
            "parent": {"data_type": "bigint"},
            "dead": {"data_type": "bool"},
            "deleted": {"data_type": "bool"},
            "title": {"data_type": "text"},
            "url": {"data_type": "text"},
        },
    )
    def items():
        state = dlt.current.resource_state()
        end = datetime.now(timezone.utc)
        newest = None
        for lo, hi in _months(_start(client, state), end):
            sql = (
                f"SELECT {', '.join(f'`{c}`' for c in COLUMNS)} FROM `{SOURCE_TABLE}` "
                "WHERE `timestamp` >= @lo AND `timestamp` < @hi AND id IS NOT NULL"
            )
            table = _query(client, sql, lo=lo, hi=hi).to_arrow(create_bqstorage_client=False)
            if table.num_rows:
                top = max(t for t in table.column("timestamp").to_pylist() if t is not None)
                newest = top if newest is None else max(newest, top)
                yield table
        if newest is not None:
            state["newest"] = newest.isoformat()

    return bigquery_adapter(items, partition="timestamp", cluster=["by"])
