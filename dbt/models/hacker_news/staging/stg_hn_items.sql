-- Staging: Hacker News items by known users, without deleted or dead (flagged) items.
-- score and descendants are the values at the last load, not at posting time.
SELECT
    id AS item_id,
    type AS item_type,
    `by` AS user_name,
    `timestamp` AS created_at,
    score,
    descendants,
    parent AS parent_id,
    title,
    url,
    DATE(`timestamp`) AS created_date
FROM {{ source("hacker_news", "items") }}
WHERE
    `by` IS NOT NULL
    AND NOT COALESCE(deleted, FALSE)
    AND NOT COALESCE(dead, FALSE)
