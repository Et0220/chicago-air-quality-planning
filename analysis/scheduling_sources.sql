WITH selected AS (
    SELECT column1::VARCHAR AS venue_key, column2::VARCHAR AS monitor_key,
        column3::DOUBLE AS latitude, column4::DOUBLE AS longitude
    FROM VALUES {assignments}
),
hourly AS (
    SELECT s.venue_key, f.monitor_key, f.site_key, f.observed_hour_utc,
        f.chicago_local_date AS local_date, f.chicago_local_hour AS local_hour,
        f.measurement_standard AS pm25, f.row_hash, f.year, f.s12_batch,
        f.commit_generation,
        CASE WHEN f.chicago_local_hour >= {morning_start}
            AND f.chicago_local_hour < {morning_end} THEN 'morning'
            WHEN f.chicago_local_hour >= {afternoon_start}
            AND f.chicago_local_hour < {afternoon_end} THEN 'afternoon'
        END AS session_window
    FROM {schema}.CHICAGO_EPA_HOURLY f
    JOIN selected s ON f.monitor_key = s.monitor_key
        AND ROUND(f.latitude, 5) = s.latitude
        AND ROUND(f.longitude, 5) = s.longitude
    WHERE f.parameter_code = '{parameter}' AND f.is_hour_aligned
        AND NOT f.pm25_advisory_superseded AND f.unit_standard = 'µg/m³'
        AND f.measurement_standard >= 0
),
common_hours AS (
    SELECT observed_hour_utc FROM hourly WHERE session_window IS NOT NULL
    GROUP BY 1 HAVING COUNT(DISTINCT venue_key) = (SELECT COUNT(*) FROM selected)
),
daily_windows AS (
    SELECT venue_key, local_date, session_window, COUNT(*) AS n_hours,
        AVG(pm25) AS mean_pm25
    FROM hourly JOIN common_hours USING (observed_hour_utc)
    GROUP BY 1, 2, 3
),
shared_dates AS (
    SELECT local_date FROM daily_windows GROUP BY 1
    HAVING COUNT(*) = 2 * (SELECT COUNT(*) FROM selected)
        AND MIN(n_hours) >= {minimum_hours}
)
SELECT 'hourly' AS source, OBJECT_CONSTRUCT_KEEP_NULL(h.*) AS payload FROM hourly h
UNION ALL SELECT 'daily', OBJECT_CONSTRUCT_KEEP_NULL(d.*)
    FROM daily_windows d JOIN shared_dates USING (local_date)
UNION ALL SELECT 'warehouse_commit', OBJECT_CONSTRUCT_KEEP_NULL(c.*)
    FROM {schema}.WAREHOUSE_COMMIT c
UNION ALL SELECT 'metadata',
    OBJECT_CONSTRUCT('snapshot_utc', CURRENT_TIMESTAMP()::TIMESTAMP_NTZ::VARCHAR)
