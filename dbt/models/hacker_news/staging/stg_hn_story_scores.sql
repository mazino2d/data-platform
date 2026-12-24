-- Stories with the time their score counts as known: score and descendants are final
-- values (from the last load), so feature groups see them only 7 days after posting.
-- A table partitioned on score_known_at, unlike the other staging views: the feature
-- partials read only the days they rebuild.
{{ config(
    materialized='table',
    partition_by={'field': 'score_known_at', 'data_type': 'timestamp', 'granularity': 'day'},
) }}
SELECT
    item_id,
    user_name,
    created_at,
    score,
    descendants,
    TIMESTAMP_ADD(created_at, INTERVAL 7 DAY) AS score_known_at
FROM {{ ref("stg_hn_items") }}
WHERE item_type = 'story'
