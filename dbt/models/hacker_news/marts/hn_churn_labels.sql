-- Churn labels for the feature store demo: one row per user and Monday (as_of) for users
-- active in the 90 days before as_of; active_next_14d is 1 if they post anything in
-- [as_of, as_of + 14 days). Only as_of dates with 90 days of history behind them and 14
-- complete days after them; the newest loaded day may be partial, so it does not count.
WITH daily AS (
    SELECT DISTINCT
        user_name,
        created_date
    FROM {{ ref("stg_hn_items") }}
),

bounds AS (
    SELECT
        DATE_ADD(MIN(created_date), INTERVAL 90 DAY) AS first_as_of,
        DATE_SUB(MAX(created_date), INTERVAL 14 DAY) AS last_as_of
    FROM daily
),

-- Mondays: DATE_TRUNC to the week starting on Monday, after first_as_of.
weeks AS (
    SELECT as_of
    FROM bounds
    CROSS JOIN
        UNNEST(GENERATE_DATE_ARRAY(
            DATE_ADD(DATE_TRUNC(bounds.first_as_of, ISOWEEK), INTERVAL 7 DAY), bounds.last_as_of, INTERVAL 7 DAY
        )) AS as_of
),

spine AS (
    SELECT DISTINCT
        daily.user_name,
        weeks.as_of
    FROM weeks
    INNER JOIN daily
        ON
            weeks.as_of > daily.created_date
            AND DATE_SUB(weeks.as_of, INTERVAL 90 DAY) <= daily.created_date
),

future AS (
    SELECT DISTINCT
        daily.user_name,
        weeks.as_of
    FROM weeks
    INNER JOIN daily
        ON
            weeks.as_of <= daily.created_date
            AND DATE_ADD(weeks.as_of, INTERVAL 14 DAY) > daily.created_date
)

SELECT
    spine.user_name,
    spine.as_of,
    CAST(future.user_name IS NOT NULL AS INT64) AS active_next_14d
FROM spine
LEFT JOIN future
    ON
        spine.user_name = future.user_name
        AND spine.as_of = future.as_of
