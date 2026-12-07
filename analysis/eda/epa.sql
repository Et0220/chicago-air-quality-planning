-- Full archive. Keep pollutant and standardized unit separate at every grain.
SELECT year AS archive_year, parameter_code, unit_standard AS unit,
    COUNT(*) AS row_count, COUNT(DISTINCT site_key) AS sites,
    COUNT(DISTINCT monitor_key) AS monitors,
    COUNT_IF(measurement_standard IS NULL) AS missing,
    COUNT_IF(measurement_standard < 0) AS negative,
    COUNT_IF(measurement_standard = 0) AS zero,
    COUNT_IF(measurement_standard > 0 AND measurement_standard < 0.1) AS below_0_1,
    COUNT_IF(measurement_standard >= 0.1 AND measurement_standard < 1) AS below_1,
    COUNT_IF(measurement_standard >= 1 AND measurement_standard < 10) AS below_10,
    COUNT_IF(measurement_standard >= 10 AND measurement_standard < 100) AS below_100,
    COUNT_IF(measurement_standard >= 100 AND measurement_standard < 1000) AS below_1000,
    COUNT_IF(measurement_standard >= 1000) AS at_least_1000,
    COUNT_IF(NULLIF(TRIM(qualifier), '') IS NOT NULL) AS qualified,
    COUNT_IF(pm25_advisory_superseded) AS advisory,
    COUNT_IF(NOT is_hour_aligned) AS nonaligned,
    COUNT_IF(site_sk = '0' OR monitor_sk = '0') AS unknown_dimension,
    MIN(measurement_standard) AS minimum, MAX(measurement_standard) AS maximum,
    APPROX_PERCENTILE(measurement_standard, 0.05) AS p05,
    APPROX_PERCENTILE(measurement_standard, 0.50) AS p50,
    APPROX_PERCENTILE(measurement_standard, 0.95) AS p95,
    APPROX_PERCENTILE(measurement_standard, 0.99) AS p99
FROM {db}.ANALYTICS.FACT_EPA_HOURLY
WHERE year BETWEEN 1990 AND 2026
GROUP BY GROUPING SETS (
    (year, parameter_code, unit_standard),
    (parameter_code, unit_standard)
)
ORDER BY archive_year NULLS FIRST, parameter_code, unit
