CREATE SCHEMA IF NOT EXISTS {db}.SERVING_DATA;
CREATE SCHEMA IF NOT EXISTS {db}.SERVING;

CREATE TABLE IF NOT EXISTS {db}.SERVING_DATA.S19_RELEASE (
    release_id VARCHAR NOT NULL PRIMARY KEY,
    s19_query_id VARCHAR NOT NULL, s19_snapshot_at_utc TIMESTAMP_NTZ NOT NULL,
    s18_sha256 VARCHAR NOT NULL, published_at_utc TIMESTAMP_NTZ NOT NULL,
    shared_days NUMBER NOT NULL, first_shared_date DATE NOT NULL,
    last_shared_date DATE NOT NULL, elevated_threshold_ug_m3 DOUBLE NOT NULL,
    morning_start TIME NOT NULL, morning_end TIME NOT NULL,
    afternoon_start TIME NOT NULL, afternoon_end TIME NOT NULL,
    local_timezone VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS {db}.SERVING_DATA.S19_VENUE (
    release_id VARCHAR NOT NULL, venue_key VARCHAR NOT NULL, venue_name VARCHAR NOT NULL,
    activity_point VARCHAR NOT NULL, latitude DOUBLE NOT NULL, longitude DOUBLE NOT NULL,
    historical_status VARCHAR NOT NULL, epa_monitor_key VARCHAR, epa_distance_km DOUBLE,
    nearest_epa_monitor_key VARCHAR, nearest_epa_distance_km DOUBLE,
    independent_paired_days NUMBER, first_paired_date DATE, last_paired_date DATE,
    series_representative VARCHAR, venues_on_series NUMBER,
    airnow_status VARCHAR NOT NULL, airnow_site_id VARCHAR, airnow_distance_km DOUBLE,
    purpleair_status VARCHAR NOT NULL, purpleair_sensor_id NUMBER, purpleair_distance_km DOUBLE,
    PRIMARY KEY (release_id, venue_key)
);

CREATE TABLE IF NOT EXISTS {db}.SERVING_DATA.S19_DAY (
    release_id VARCHAR NOT NULL, venue_key VARCHAR NOT NULL, local_date DATE NOT NULL,
    season VARCHAR NOT NULL, day_type VARCHAR NOT NULL,
    morning_n NUMBER NOT NULL, morning_mean DOUBLE NOT NULL,
    morning_elevated_hours NUMBER NOT NULL, afternoon_n NUMBER NOT NULL,
    afternoon_mean DOUBLE NOT NULL, afternoon_elevated_hours NUMBER NOT NULL,
    afternoon_minus_morning DOUBLE NOT NULL,
    PRIMARY KEY (release_id, venue_key, local_date)
);

CREATE TABLE IF NOT EXISTS {db}.SERVING_DATA.S19_EPISODE (
    release_id VARCHAR NOT NULL, venue_key VARCHAR NOT NULL,
    start_utc TIMESTAMP_NTZ NOT NULL, end_exclusive_utc TIMESTAMP_NTZ NOT NULL,
    start_local_date DATE NOT NULL, observed_hours NUMBER NOT NULL,
    peak_pm25 DOUBLE NOT NULL, start_adjacent_hour_missing BOOLEAN NOT NULL,
    end_adjacent_hour_missing BOOLEAN NOT NULL,
    PRIMARY KEY (release_id, venue_key, start_utc)
);

CREATE OR REPLACE VIEW {db}.SERVING_DATA.ACTIVE_RELEASE AS
SELECT * FROM {db}.SERVING_DATA.S19_RELEASE
QUALIFY ROW_NUMBER() OVER (ORDER BY published_at_utc DESC, release_id DESC) = 1;
