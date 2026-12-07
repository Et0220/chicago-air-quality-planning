-- Gaps are within each observed monitor-year span, not a claim of expected 24/7 sampling.
WITH local_hours AS (
    SELECT monitor_key, parameter_code, YEAR(chicago_local_date) AS local_year,
        DECODE(MONTH(chicago_local_date), 12, 'Winter', 1, 'Winter', 2, 'Winter',
            3, 'Spring', 4, 'Spring', 5, 'Spring', 6, 'Summer', 7, 'Summer',
            8, 'Summer', 'Fall') AS season,
        observed_hour_utc, is_hour_aligned,
        IFF(is_hour_aligned AND NOT pm25_advisory_superseded AND measurement_standard >= 0
            AND unit_standard = 'µg/m³', measurement_standard, NULL) AS eligible
    FROM {db}.ANALYTICS.CHICAGO_EPA_HOURLY
    WHERE parameter_code IN ('88101', '88502') AND chicago_local_date IS NOT NULL
)
SELECT monitor_key, parameter_code, local_year, season, COUNT(*) AS row_count,
    MIN(IFF(is_hour_aligned, observed_hour_utc, NULL)) AS first_aligned_hour,
    MAX(IFF(is_hour_aligned, observed_hour_utc, NULL)) AS last_aligned_hour,
    COUNT(DISTINCT IFF(is_hour_aligned, observed_hour_utc, NULL)) AS observed_hours,
    COUNT(DISTINCT IFF(eligible IS NOT NULL, observed_hour_utc, NULL)) AS eligible_hours,
    DATEDIFF('hour', first_aligned_hour, last_aligned_hour) + 1 AS span_hours,
    span_hours - observed_hours AS unobserved_hours_in_span,
    AVG(eligible) AS eligible_mean_pm25
FROM local_hours
GROUP BY GROUPING SETS (
    (monitor_key, parameter_code, local_year),
    (monitor_key, parameter_code, local_year, season)
)
ORDER BY parameter_code, local_year, monitor_key, season NULLS FIRST
