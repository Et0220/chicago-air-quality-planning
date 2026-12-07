CREATE OR REPLACE SECURE VIEW {db}.SERVING.LIVE_SENSOR_LATEST COPY GRANTS AS
WITH latest AS (
    SELECT h.* FROM {db}.SILVER.PA_HOURLY h
    WHERE cohort = 'campaign_3min' AND window_closed
    QUALIFY ROW_NUMBER() OVER (PARTITION BY sensor_id ORDER BY observed_hour_utc DESC) = 1
),
accepted AS (
    SELECT h.* FROM {db}.SILVER.PA_HOURLY h
    WHERE cohort = 'campaign_3min' AND window_closed AND is_eligible
    QUALIFY ROW_NUMBER() OVER (PARTITION BY sensor_id ORDER BY observed_hour_utc DESC) = 1
),
location AS (
    SELECT h.sensor_id, h.observed_hour_utc, MIN(p.latitude) AS latitude,
        MIN(p.longitude) AS longitude
    FROM accepted h
    JOIN {db}.SILVER.PA_REPORT p
        ON p.sensor_id = h.sensor_id
        AND DATE_TRUNC('hour', p.report_ts_utc) = h.observed_hour_utc
        AND p.is_outdoor AND p.is_usable
        AND ARRAY_CONTAINS(p.source_record_id::VARIANT, h.source_record_ids)
    GROUP BY 1,2,h.valid_report_count
    HAVING COUNT(*) = h.valid_report_count
        AND COUNT(p.latitude) = COUNT(*) AND COUNT(p.longitude) = COUNT(*)
        AND MIN(p.latitude) = MAX(p.latitude) AND MIN(p.longitude) = MAX(p.longitude)
),
clock AS (SELECT CONVERT_TIMEZONE('UTC', CURRENT_TIMESTAMP())::TIMESTAMP_NTZ AS now_utc)
SELECT h.sensor_id, g.latitude, g.longitude,
    h.observed_hour_utc AS latest_closed_hour_utc,
    h.is_eligible AS latest_closed_hour_eligible, h.quality_flags AS latest_quality_flags,
    a.observed_hour_utc AS observed_hour_utc,
    CONVERT_TIMEZONE('UTC', 'America/Chicago', a.observed_hour_utc) AS chicago_hour,
    a.pm25_corrected AS pm25_corrected_ug_m3,
    GREATEST(a.pm25_corrected, 0) AS pm25_display_ug_m3, a.pm25_cf1_mean AS pm25_cf1_ug_m3,
    a.valid_report_count, a.expected_reports, a.sample_completeness,
    a.method_version, a.processed_at_utc,
    DATEDIFF('second', DATEADD('hour', 1, a.observed_hour_utc), now_utc) / 60.0
        AS age_minutes,
    {freshness_minutes} AS freshness_limit_minutes,
    COALESCE(age_minutes > freshness_limit_minutes, TRUE) AS is_stale,
    CASE WHEN a.observed_hour_utc IS NULL THEN 'no_accepted_hour'
        WHEN is_stale THEN 'stale'
        WHEN NOT h.is_eligible THEN 'newer_hour_ineligible'
        ELSE 'fresh' END AS freshness_status
FROM latest h LEFT JOIN accepted a USING (sensor_id)
LEFT JOIN location g ON a.sensor_id = g.sensor_id AND a.observed_hour_utc = g.observed_hour_utc
CROSS JOIN clock;

CREATE OR REPLACE SECURE VIEW {db}.SERVING.AIRNOW_LATEST COPY GRANTS AS
WITH latest AS (
    SELECT a.* FROM {db}.SILVER.AIRNOW_HOURLY a
    WHERE is_in_study_area AND pollutant = 'PM25'
    QUALIFY COALESCE(COUNT_IF(concentration_usable OR aqi_usable)
        OVER (PARTITION BY airnow_site_id), 0) > 0
        AND ROW_NUMBER() OVER (PARTITION BY airnow_site_id ORDER BY observed_hour_utc DESC) = 1
),
clock AS (SELECT CONVERT_TIMEZONE('UTC', CURRENT_TIMESTAMP())::TIMESTAMP_NTZ AS now_utc)
SELECT a.airnow_site_id, a.site_name, a.latitude, a.longitude, a.pollutant,
    a.observed_hour_utc,
    CONVERT_TIMEZONE('UTC', 'America/Chicago', a.observed_hour_utc) AS chicago_hour,
    IFF(a.concentration_usable, a.concentration_standard, NULL) AS pm25_ug_m3,
    IFF(a.aqi_usable, a.aqi, NULL) AS preliminary_nowcast_aqi,
    a.is_preliminary, a.observation_status, a.concentration_usable, a.aqi_usable,
    a.is_withdrawn, a.source_retrieved_at_utc, a.method_version, a.quality_flags,
    DATEDIFF('second', DATEADD('hour', 1, a.observed_hour_utc), now_utc) / 60.0
        AS age_minutes,
    {freshness_minutes} AS freshness_limit_minutes,
    age_minutes > freshness_limit_minutes AS is_stale,
    CASE WHEN is_stale THEN 'stale'
        WHEN NOT a.concentration_usable AND NOT a.aqi_usable THEN 'no_usable_observation'
        ELSE 'fresh' END AS freshness_status
FROM latest a CROSS JOIN clock;
