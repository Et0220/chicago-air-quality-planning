CREATE OR REPLACE SECURE VIEW {db}.SERVING.COVERAGE COPY GRANTS AS
SELECT v.release_id, r.s19_query_id, r.s19_snapshot_at_utc, r.published_at_utc,
    v.venue_key, v.venue_name, v.activity_point, v.latitude, v.longitude,
    v.historical_status, v.epa_monitor_key, v.epa_distance_km,
    v.nearest_epa_monitor_key, v.nearest_epa_distance_km,
    v.independent_paired_days, v.first_paired_date, v.last_paired_date,
    v.series_representative, v.venues_on_series,
    COALESCE(v.venues_on_series > 1, FALSE) AS shared_monitor,
    v.series_representative IS NOT NULL AS in_historical_comparison,
    IFF(v.series_representative IS NOT NULL, r.shared_days, NULL) AS shared_days,
    IFF(v.series_representative IS NOT NULL, r.first_shared_date, NULL) AS first_shared_date,
    IFF(v.series_representative IS NOT NULL, r.last_shared_date, NULL) AS last_shared_date,
    v.airnow_status, v.airnow_site_id, v.airnow_distance_km,
    v.purpleair_status, v.purpleair_sensor_id, v.purpleair_distance_km
FROM {db}.SERVING_DATA.S19_VENUE v
JOIN {db}.SERVING_DATA.ACTIVE_RELEASE r USING (release_id);

CREATE OR REPLACE VIEW {db}.SERVING_DATA.WINDOW_STATISTICS AS
WITH windows AS (
    SELECT d.release_id, d.venue_key, d.local_date, d.season, d.day_type,
        YEAR(d.local_date) AS calendar_year, 'morning' AS session_window,
        d.morning_n AS hours, d.morning_mean AS daily_pm25,
        d.morning_elevated_hours AS elevated_hours
    FROM {db}.SERVING_DATA.S19_DAY d
    JOIN {db}.SERVING_DATA.ACTIVE_RELEASE r USING (release_id)
    UNION ALL
    SELECT d.release_id, d.venue_key, d.local_date, d.season, d.day_type,
        YEAR(d.local_date), 'afternoon', d.afternoon_n, d.afternoon_mean,
        d.afternoon_elevated_hours
    FROM {db}.SERVING_DATA.S19_DAY d
    JOIN {db}.SERVING_DATA.ACTIVE_RELEASE r USING (release_id)
)
SELECT release_id, venue_key, session_window, calendar_year,
    COALESCE(season, 'All') AS season_scope, day_scope.value::VARCHAR AS day_type_scope,
    MIN(local_date) AS first_date, MAX(local_date) AS last_date,
    COUNT(*) AS paired_days, SUM(hours) AS observation_hours,
    SUM(elevated_hours) AS elevated_hours,
    SUM(elevated_hours)::DOUBLE / NULLIF(SUM(hours), 0) AS elevated_hour_fraction,
    AVG(daily_pm25) AS mean_pm25_ug_m3,
    PERCENTILE_CONT(0.10) WITHIN GROUP (ORDER BY daily_pm25) AS p10_pm25_ug_m3,
    PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY daily_pm25) AS p25_pm25_ug_m3,
    MEDIAN(daily_pm25) AS median_pm25_ug_m3,
    PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY daily_pm25) AS p75_pm25_ug_m3,
    PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY daily_pm25) AS p90_pm25_ug_m3
FROM windows
CROSS JOIN LATERAL FLATTEN(INPUT => ARRAY_CONSTRUCT(
    'All', windows.day_type,
    DECODE(DAYOFWEEKISO(windows.local_date), 1, 'Monday', 2, 'Tuesday', 3, 'Wednesday',
        4, 'Thursday', 5, 'Friday', 6, 'Saturday', 7, 'Sunday')
)) day_scope
GROUP BY release_id, venue_key, session_window, day_type_scope, CUBE (calendar_year, season);

CREATE OR REPLACE SECURE VIEW {db}.SERVING.VENUE_WINDOW_SUMMARY COPY GRANTS AS
SELECT w.release_id, w.venue_key, v.venue_name, v.epa_monitor_key,
    v.epa_distance_km, v.shared_monitor, v.series_representative,
    w.session_window, w.calendar_year, w.season_scope AS season, w.day_type_scope AS day_type,
    IFF(w.session_window = 'morning', r.morning_start, r.afternoon_start) AS local_start,
    IFF(w.session_window = 'morning', r.morning_end, r.afternoon_end) AS local_end_exclusive,
    r.local_timezone, w.first_date, w.last_date, w.paired_days, w.observation_hours,
    w.elevated_hours, w.elevated_hour_fraction, r.elevated_threshold_ug_m3,
    w.mean_pm25_ug_m3, w.median_pm25_ug_m3
FROM {db}.SERVING_DATA.WINDOW_STATISTICS w
JOIN {db}.SERVING.COVERAGE v USING (release_id, venue_key)
JOIN {db}.SERVING_DATA.ACTIVE_RELEASE r USING (release_id);

CREATE OR REPLACE SECURE VIEW {db}.SERVING.VENUE_SEASON_DISTRIBUTION COPY GRANTS AS
SELECT w.release_id, w.venue_key, v.venue_name, v.epa_monitor_key, v.epa_distance_km,
    v.shared_monitor, v.series_representative, w.session_window, w.calendar_year,
    w.season_scope AS season, w.day_type_scope AS day_type,
    w.first_date, w.last_date, w.paired_days, w.observation_hours,
    w.mean_pm25_ug_m3, w.p10_pm25_ug_m3, w.p25_pm25_ug_m3,
    w.median_pm25_ug_m3, w.p75_pm25_ug_m3, w.p90_pm25_ug_m3
FROM {db}.SERVING_DATA.WINDOW_STATISTICS w
JOIN {db}.SERVING.COVERAGE v USING (release_id, venue_key)
WHERE w.season_scope <> 'All';

CREATE OR REPLACE SECURE VIEW {db}.SERVING.PAIRED_WINDOW_DIFF COPY GRANTS AS
WITH days AS (
    SELECT d.*, YEAR(local_date) AS calendar_year, v.epa_monitor_key
    FROM {db}.SERVING_DATA.S19_DAY d
    JOIN {db}.SERVING_DATA.ACTIVE_RELEASE r USING (release_id)
    JOIN {db}.SERVING_DATA.S19_VENUE v USING (release_id, venue_key)
),
representatives AS (
    SELECT d.* FROM days d
    JOIN {db}.SERVING_DATA.S19_VENUE v USING (release_id, venue_key)
    WHERE d.venue_key = v.series_representative
),
locations AS (
    SELECT a.release_id, a.venue_key, b.venue_key AS comparison_venue_key,
        a.local_date, a.season, a.day_type, a.calendar_year,
        a.morning_mean - b.morning_mean AS morning,
        a.afternoon_mean - b.afternoon_mean AS afternoon,
        a.afternoon_minus_morning - b.afternoon_minus_morning AS afternoon_shift_difference
    FROM representatives a JOIN representatives b
        ON a.release_id = b.release_id AND a.local_date = b.local_date
        AND a.venue_key > b.venue_key
),
differences AS (
    SELECT release_id, venue_key, NULL::VARCHAR AS comparison_venue_key,
        local_date, season, day_type, calendar_year,
        'afternoon_minus_morning' AS comparison, afternoon_minus_morning AS delta
    FROM days
    UNION ALL
    SELECT release_id, venue_key, comparison_venue_key, local_date, season, day_type,
        calendar_year, LOWER(comparison), delta
    FROM locations UNPIVOT (delta FOR comparison IN (morning, afternoon, afternoon_shift_difference))
),
statistics AS (
    SELECT release_id, venue_key, comparison_venue_key, comparison, calendar_year,
        COALESCE(season, 'All') AS season_scope, day_scope.value::VARCHAR AS day_type_scope,
        MIN(local_date) AS first_date, MAX(local_date) AS last_date, COUNT(*) AS paired_days,
        AVG(delta) AS mean_diff_ug_m3, MEDIAN(delta) AS median_diff_ug_m3,
        PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY delta) AS p25_diff_ug_m3,
        PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY delta) AS p75_diff_ug_m3,
        COALESCE(COUNT_IF(delta < -1e-9), 0) AS days_lower,
        COALESCE(COUNT_IF(delta > 1e-9), 0) AS days_higher,
        COALESCE(COUNT_IF(ABS(delta) <= 1e-9), 0) AS days_tied
    FROM differences
    CROSS JOIN LATERAL FLATTEN(INPUT => ARRAY_CONSTRUCT(
        'All', differences.day_type,
        DECODE(DAYOFWEEKISO(differences.local_date), 1, 'Monday', 2, 'Tuesday',
            3, 'Wednesday', 4, 'Thursday', 5, 'Friday', 6, 'Saturday', 7, 'Sunday')
    )) day_scope
    GROUP BY release_id, venue_key, comparison_venue_key, comparison,
        day_type_scope, CUBE (calendar_year, season)
)
SELECT s.release_id, s.venue_key, a.venue_name, a.epa_monitor_key, a.epa_distance_km,
    a.shared_monitor, a.series_representative, s.comparison_venue_key,
    b.venue_name AS comparison_venue_name, b.epa_monitor_key AS comparison_epa_monitor_key,
    b.epa_distance_km AS comparison_epa_distance_km, b.shared_monitor AS comparison_shared_monitor,
    s.comparison, s.calendar_year, s.season_scope AS season, s.day_type_scope AS day_type,
    s.first_date, s.last_date, s.paired_days, s.mean_diff_ug_m3, s.median_diff_ug_m3,
    s.p25_diff_ug_m3, s.p75_diff_ug_m3, s.days_lower, s.days_higher, s.days_tied
FROM statistics s JOIN {db}.SERVING.COVERAGE a USING (release_id, venue_key)
LEFT JOIN {db}.SERVING.COVERAGE b ON s.release_id=b.release_id
    AND s.comparison_venue_key=b.venue_key;

CREATE OR REPLACE SECURE VIEW {db}.SERVING.EPISODES COPY GRANTS AS
WITH membership AS (
    SELECT release_id, series_representative,
        ARRAY_AGG(venue_key) WITHIN GROUP (ORDER BY venue_key) AS venue_keys,
        ARRAY_AGG(venue_name) WITHIN GROUP (ORDER BY venue_key) AS venue_names
    FROM {db}.SERVING_DATA.S19_VENUE WHERE series_representative IS NOT NULL GROUP BY 1,2
)
SELECT e.release_id, e.venue_key AS series_representative, v.epa_monitor_key,
    m.venue_keys, m.venue_names, v.shared_monitor, e.start_utc, e.end_exclusive_utc,
    e.start_local_date, YEAR(e.start_local_date) AS calendar_year, e.observed_hours,
    e.peak_pm25 AS peak_pm25_ug_m3, r.elevated_threshold_ug_m3,
    e.start_adjacent_hour_missing, e.end_adjacent_hour_missing
FROM {db}.SERVING_DATA.S19_EPISODE e
JOIN {db}.SERVING_DATA.ACTIVE_RELEASE r USING (release_id)
JOIN {db}.SERVING.COVERAGE v USING (release_id, venue_key)
JOIN membership m ON e.release_id = m.release_id AND e.venue_key = m.series_representative;
