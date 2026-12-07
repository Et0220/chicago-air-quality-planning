-- One statement keeps the PurpleAir and AirNow tables on the same committed snapshot.
WITH params AS (
    SELECT %s::TIMESTAMP_NTZ AS start_utc, %s::TIMESTAMP_NTZ AS cutoff_utc
), pa AS (
    SELECT p.*, ABS(pm25_cf1_a - pm25_cf1_b) AS ab_gap,
        (pm25_cf1_a + pm25_cf1_b) / 2 AS raw_cf1,
        DATEDIFF('second', LAG(report_ts_utc) OVER (
            PARTITION BY p.cohort, p.sensor_id ORDER BY p.report_ts_utc
        ), p.report_ts_utc) AS interval_seconds
    FROM {db}.SILVER.PA_REPORT p, params
    WHERE p.report_ts_utc < cutoff_utc AND p.cohort IN ('campaign_3min', 'prior_trial')
), pa_profile AS (
    SELECT cohort, COUNT(*) AS reports, COUNT(DISTINCT sensor_id) AS reporting_sensors,
        COUNT(DISTINCT IFF(is_usable, sensor_id, NULL)) AS usable_sensors,
        COUNT_IF(is_usable) AS usable_reports,
        COALESCE(SUM(GREATEST(retrieval_count - 1, 0)), 0) AS duplicate_deliveries,
        COUNT_IF(humidity_pct IS NULL) AS missing_humidity,
        COUNT_IF(pm25_cf1_a IS NULL OR pm25_cf1_b IS NULL) AS missing_channels,
        COUNT_IF(report_age_seconds > 180) AS late_over_180_seconds,
        MIN(report_ts_utc) AS first_report_utc, MAX(report_ts_utc) AS last_report_utc,
        APPROX_PERCENTILE(interval_seconds, 0.50) AS interval_p50_seconds,
        APPROX_PERCENTILE(report_age_seconds, 0.95) AS report_age_p95_seconds,
        APPROX_PERCENTILE(ab_gap, 0.50) AS ab_gap_p50,
        APPROX_PERCENTILE(ab_gap, 0.95) AS ab_gap_p95,
        APPROX_PERCENTILE(humidity_pct, 0.05) AS humidity_p05,
        APPROX_PERCENTILE(humidity_pct, 0.95) AS humidity_p95,
        MAX(raw_cf1) AS raw_cf1_max
    FROM pa GROUP BY cohort
), pa_flags AS (
    SELECT cohort, f.value::VARCHAR AS reason, COUNT(*) AS reports
    FROM pa, LATERAL FLATTEN(INPUT => quality_flags) f GROUP BY 1, 2
), pa_hours AS (
    SELECT h.sensor_id, h.observed_hour_utc, h.report_count, h.valid_report_count,
        h.is_eligible, h.pm25_cf1_mean, h.pm25_corrected
    FROM {db}.SILVER.PA_HOURLY h, params
    WHERE h.cohort = 'campaign_3min' AND h.window_closed
      AND h.observed_hour_utc >= start_utc AND DATEADD(hour, 1, h.observed_hour_utc) <= cutoff_utc
), air AS (
    SELECT a.* FROM {db}.SILVER.AIRNOW_HOURLY a, params
    WHERE a.is_in_study_area AND a.observed_hour_utc < cutoff_utc
), air_profile AS (
    SELECT pollutant, unit_standard AS unit, COUNT(*) AS station_hours,
        COUNT(DISTINCT airnow_site_id) AS stations,
        COUNT_IF(concentration_usable) AS usable_concentration,
        COUNT_IF(aqi_usable) AS usable_aqi,
        COUNT_IF(observation_status = 'blank_slot') AS blank,
        COUNT_IF(observation_status = 'aqi_only') AS aqi_only,
        COUNT_IF(is_withdrawn) AS withdrawn,
        COUNT_IF(concentration_raw < 0) AS negative_raw,
        COUNT_IF(observed_snapshot_count > 1) AS repeated_station_hours,
        COUNT_IF(value_variants > 1) AS changed_station_hours,
        MIN(observed_hour_utc) AS first_hour_utc, MAX(observed_hour_utc) AS last_hour_utc,
        APPROX_PERCENTILE(IFF(concentration_usable, concentration_standard, NULL), 0.05) AS p05,
        APPROX_PERCENTILE(IFF(concentration_usable, concentration_standard, NULL), 0.50) AS p50,
        APPROX_PERCENTILE(IFF(concentration_usable, concentration_standard, NULL), 0.95) AS p95
    FROM air GROUP BY pollutant, unit_standard
), air_stations AS (
    SELECT a.airnow_site_id, MAX(a.site_name) AS site_name,
        COUNT(*) AS station_hours, COUNT_IF(a.concentration_usable) AS usable_hours,
        COUNT_IF(a.value_variants > 1) AS changed_hours,
        MIN(a.observed_hour_utc) AS first_hour_utc, MAX(a.observed_hour_utc) AS last_hour_utc
    FROM air a, params
    WHERE a.pollutant = 'PM25' AND a.observed_hour_utc >= start_utc
    GROUP BY a.airnow_site_id
)
SELECT 'pa_profile' AS dataset, OBJECT_CONSTRUCT_KEEP_NULL(p.*) AS payload FROM pa_profile p
UNION ALL SELECT 'pa_flags', OBJECT_CONSTRUCT_KEEP_NULL(p.*) FROM pa_flags p
UNION ALL SELECT 'pa_hours', OBJECT_CONSTRUCT_KEEP_NULL(p.*) FROM pa_hours p
UNION ALL SELECT 'air_profile', OBJECT_CONSTRUCT_KEEP_NULL(a.*) FROM air_profile a
UNION ALL SELECT 'air_stations', OBJECT_CONSTRUCT_KEEP_NULL(a.*) FROM air_stations a
UNION ALL SELECT 'metadata', OBJECT_CONSTRUCT(
    'statement_at_utc', CURRENT_TIMESTAMP()::TIMESTAMP_NTZ::VARCHAR
)
