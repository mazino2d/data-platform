{#
  When something happened on the device, bounded by when the endpoint received it.
  The app sends telemetry in batches, sometimes days late, so received_at is the wrong
  time for dates and durations; but device clocks can be wrong. The device time is kept
  only when it is no later than received_at plus the allowed skew and no older than the
  allowed age; otherwise (or when it is missing) received_at stands in for it.
#}
{% macro bounded_device_time(device_time, received_at) -%}
    CASE
        WHEN {{ device_time }} <= TIMESTAMP_ADD({{ received_at }}, INTERVAL {{ var("device_time_max_skew_minutes") }} MINUTE)
            AND {{ device_time }} >= TIMESTAMP_SUB({{ received_at }}, INTERVAL {{ var("device_time_max_age_days") }} DAY)
            THEN {{ device_time }}
        ELSE {{ received_at }}
    END
{%- endmacro %}
