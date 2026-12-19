-- Fact: crm_sends — one row per push the crm service tried to send, kept
-- indefinitely like the other telemetry facts. A message goes to every device
-- of every recipient, and the crm service claims each (message_id, uid,
-- device_id) once, so the row's key hashes all three. message_id embeds group
-- IDs, so only the hash is kept. Rows written before device_id existed fall
-- back to platform and sent_at.
SELECT
    sent_at,
    source,
    source_id,
    category,
    uid,
    platform,
    locale,
    result,
    TO_HEX(SHA256(CONCAT(
        message_id, '|', uid, '|',
        COALESCE(device_id, CONCAT(platform, '|', CAST(sent_at AS STRING)))
    ))) AS send_id,
    DATE(sent_at) AS send_date
FROM {{ ref("stg_crm_sends") }}
