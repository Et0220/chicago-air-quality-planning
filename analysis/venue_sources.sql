WITH parameters AS (
    SELECT CURRENT_TIMESTAMP()::TIMESTAMP_NTZ AS snapshot_utc,
        DATEADD(hour, -{live_lookback_hours}, snapshot_utc) AS live_start
),
epa_daily AS (
    SELECT monitor_key, site_key, ROUND(latitude, 5)::DOUBLE AS lat_key,
        ROUND(longitude, 5)::DOUBLE AS lon_key,
        chicago_local_date,
        COUNT_IF(chicago_local_hour >= {morning_start}
            AND chicago_local_hour < {morning_end}) AS morning_hours,
        COUNT_IF(chicago_local_hour >= {afternoon_start}
            AND chicago_local_hour < {afternoon_end}) AS afternoon_hours
    FROM {analytics}.CHICAGO_EPA_HOURLY
    WHERE parameter_code = '{historical_parameter_code}'
        AND is_hour_aligned AND NOT pm25_advisory_superseded
        AND unit_standard = 'µg/m³' AND measurement_standard >= 0
        AND latitude BETWEEN 41 AND 43 AND longitude BETWEEN -89 AND -86
        AND (chicago_local_hour >= {morning_start}
            AND chicago_local_hour < {morning_end}
            OR chicago_local_hour >= {afternoon_start}
            AND chicago_local_hour < {afternoon_end})
    GROUP BY 1, 2, 3, 4, 5
),
epa_paired AS (
    SELECT *, COALESCE(morning_hours, 0) >= {minimum_hours_per_window}
        AND COALESCE(afternoon_hours, 0) >= {minimum_hours_per_window} AS paired
    FROM epa_daily
),
epa AS (
    SELECT monitor_key AS source_id, site_key,
        lat_key AS latitude, lon_key AS longitude,
        SUM(morning_hours) AS morning_hours,
        SUM(afternoon_hours) AS afternoon_hours,
        COALESCE(COUNT_IF(paired), 0) AS paired_dates,
        MIN(IFF(paired, chicago_local_date, NULL)) AS first_paired_date,
        MAX(IFF(paired, chicago_local_date, NULL)) AS last_paired_date,
        COUNT(DISTINCT IFF(paired, YEAR(chicago_local_date), NULL)) AS paired_years
    FROM epa_paired GROUP BY 1, 2, 3, 4
),
airnow AS (
    SELECT airnow_site_id AS source_id, site_name, latitude, longitude,
        observed_hour_utc AS latest_usable_hour_utc, source_record_id,
        source_snapshot_id, method_version, row_hash,
        COUNT(*) OVER (PARTITION BY airnow_site_id) AS usable_hours_in_lookback
    FROM {silver}.AIRNOW_HOURLY CROSS JOIN parameters
    WHERE pollutant = 'PM25' AND is_in_study_area AND country_code = 'US'
        AND concentration_usable AND NOT is_withdrawn
        AND observation_status = 'present' AND unit_standard = 'ug/m3'
        AND observed_hour_utc >= live_start
        AND DATEADD(hour, 1, observed_hour_utc) <= snapshot_utc
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY airnow_site_id ORDER BY observed_hour_utc DESC
    ) = 1
),
pa_recent AS (
    SELECT h.*, COUNT(*) OVER (
        PARTITION BY sensor_id
    ) AS accepted_hours_in_lookback
    FROM {silver}.PA_HOURLY h CROSS JOIN parameters
    WHERE cohort = 'campaign_3min' AND is_eligible AND window_closed
        AND observed_hour_utc >= live_start
        AND DATEADD(hour, 1, observed_hour_utc) <= snapshot_utc
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY sensor_id ORDER BY observed_hour_utc DESC
    ) = 1
),
pa AS (
    SELECT h.sensor_id::VARCHAR AS source_id,
        h.observed_hour_utc AS latest_usable_hour_utc,
        MIN(ROUND(p.latitude, 5))::DOUBLE AS latitude,
        MIN(ROUND(p.longitude, 5))::DOUBLE AS longitude,
        h.accepted_hours_in_lookback AS usable_hours_in_lookback,
        h.method_version, h.row_hash
    FROM pa_recent h
    JOIN {silver}.PA_REPORT p
        ON p.sensor_id = h.sensor_id AND p.is_usable AND p.is_outdoor
        AND DATE_TRUNC(hour, p.report_ts_utc) = h.observed_hour_utc
        AND ARRAY_CONTAINS(p.source_record_id::VARIANT, h.source_record_ids)
    GROUP BY 1, 2, 5, 6, 7, h.valid_report_count
    HAVING COUNT(*) = h.valid_report_count
        AND COUNT(p.latitude) = COUNT(*) AND COUNT(p.longitude) = COUNT(*)
        AND COUNT(DISTINCT ROUND(p.latitude, 5)) = 1
        AND COUNT(DISTINCT ROUND(p.longitude, 5)) = 1
)
SELECT 'epa' AS source, OBJECT_CONSTRUCT_KEEP_NULL(t.*) AS payload FROM epa t
UNION ALL SELECT 'airnow', OBJECT_CONSTRUCT_KEEP_NULL(t.*) FROM airnow t
UNION ALL SELECT 'purpleair', OBJECT_CONSTRUCT_KEEP_NULL(t.*) FROM pa t
UNION ALL SELECT 'warehouse_commit', OBJECT_CONSTRUCT_KEEP_NULL(t.*)
    FROM {analytics}.WAREHOUSE_COMMIT t
UNION ALL SELECT 'silver_batch', OBJECT_CONSTRUCT_KEEP_NULL(t.*)
    FROM {silver}.PROCESSED_BATCH t
UNION ALL SELECT 'metadata', OBJECT_CONSTRUCT(
    'snapshot_utc', TO_CHAR(snapshot_utc, 'YYYY-MM-DD"T"HH24:MI:SS.FF6') || 'Z'
) FROM parameters
