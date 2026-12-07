CREATE SCHEMA IF NOT EXISTS AIR_QUALITY.SILVER;

CREATE TABLE IF NOT EXISTS AIR_QUALITY.SILVER.PA_REPORT (sensor_id NUMBER,report_ts_utc TIMESTAMP_NTZ(6),cohort VARCHAR,source_record_id VARCHAR,snapshot_id VARCHAR,source_uri VARCHAR,source_generation VARCHAR,response_ts_utc TIMESTAMP_NTZ(6),first_retrieved_at_utc TIMESTAMP_NTZ(6),last_retrieved_at_utc TIMESTAMP_NTZ(6),retrieval_count NUMBER,measurement_variants NUMBER,latitude DOUBLE,longitude DOUBLE,is_outdoor BOOLEAN,pm25_cf1_a DOUBLE,pm25_cf1_b DOUBLE,humidity_pct DOUBLE,report_age_seconds NUMBER,quality_flags ARRAY,is_usable BOOLEAN,method_version VARCHAR,row_hash VARCHAR,processed_at_utc TIMESTAMP_NTZ(6));

CREATE TABLE IF NOT EXISTS AIR_QUALITY.SILVER.PA_HOURLY (sensor_id NUMBER,observed_hour_utc TIMESTAMP_NTZ(6),cohort VARCHAR,report_count NUMBER,valid_report_count NUMBER,valid_bins NUMBER,sample_span_minutes DOUBLE,expected_reports NUMBER,sample_completeness DOUBLE,window_closed BOOLEAN,missing_humidity_count NUMBER,bad_channel_count NUMBER,stale_count NUMBER,project_ab_count NUMBER,conflicting_count NUMBER,raw_mean_all_reports DOUBLE,pm25_cf1_mean DOUBLE,humidity_mean DOUBLE,channel_a_mean DOUBLE,channel_b_mean DOUBLE,epa_ab_disagreement BOOLEAN,correction_candidate DOUBLE,pm25_corrected DOUBLE,corrected_is_negative BOOLEAN,quality_flags ARRAY,is_eligible BOOLEAN,source_record_ids ARRAY,method_version VARCHAR,row_hash VARCHAR,processed_at_utc TIMESTAMP_NTZ(6));

CREATE TABLE IF NOT EXISTS AIR_QUALITY.SILVER.AIRNOW_HOURLY (airnow_site_id VARCHAR,pollutant VARCHAR,observed_hour_utc TIMESTAMP_NTZ(6),source_snapshot_id VARCHAR,source_record_id VARCHAR,last_observed_record_id VARCHAR,source_uri VARCHAR,source_generation VARCHAR,source_retrieved_at_utc TIMESTAMP_NTZ(6),time_basis VARCHAR,latitude DOUBLE,longitude DOUBLE,country_code VARCHAR,site_name VARCHAR,is_in_study_area BOOLEAN,snapshot_key_rows NUMBER,observed_snapshot_count NUMBER,value_variants NUMBER,concentration_raw DOUBLE,unit_raw VARCHAR,concentration_standard DOUBLE,unit_standard VARCHAR,aqi DOUBLE,observation_status VARCHAR,is_withdrawn BOOLEAN,concentration_usable BOOLEAN,aqi_usable BOOLEAN,is_preliminary BOOLEAN,quality_flags ARRAY,method_version VARCHAR,row_hash VARCHAR,processed_at_utc TIMESTAMP_NTZ(6));

CREATE TABLE IF NOT EXISTS AIR_QUALITY.SILVER.AIRNOW_HOUR_STATUS (observed_hour_utc TIMESTAMP_NTZ(6),source_snapshot_id VARCHAR,selected_retrieval_utc TIMESTAMP_NTZ(6),latest_seen_retrieval_utc TIMESTAMP_NTZ(6),complete_snapshots NUMBER,excluded_snapshots NUMBER,newer_excluded_snapshot BOOLEAN,method_version VARCHAR,row_hash VARCHAR,processed_at_utc TIMESTAMP_NTZ(6));

CREATE TABLE IF NOT EXISTS AIR_QUALITY.SILVER.PROCESSED_BATCH (
        batch VARCHAR NOT NULL,commit_sha256 VARCHAR NOT NULL,commit_generation VARCHAR NOT NULL,
        bronze_row_count NUMBER NOT NULL,method_version VARCHAR NOT NULL,processed_at_utc TIMESTAMP_NTZ(6),PRIMARY KEY(batch));

GRANT USAGE,CREATE TABLE,CREATE VIEW ON SCHEMA AIR_QUALITY.SILVER TO ROLE AQ_LIVE_LOADER;

GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA AIR_QUALITY.SILVER TO ROLE AQ_LIVE_LOADER;

GRANT USAGE ON SCHEMA AIR_QUALITY.SILVER TO ROLE AQ_LOADER;

GRANT SELECT ON ALL TABLES IN SCHEMA AIR_QUALITY.SILVER TO ROLE AQ_LOADER;

CREATE OR REPLACE VIEW AIR_QUALITY.SILVER.PA_HOURLY_ACCEPTED AS
            SELECT *,CONVERT_TIMEZONE('UTC','America/Chicago',observed_hour_utc) AS chicago_hour,
              DATEDIFF('minute',observed_hour_utc,CONVERT_TIMEZONE('UTC','America/Chicago',observed_hour_utc)) AS chicago_utc_offset_minutes,
              GREATEST(pm25_corrected,0) AS pm25_corrected_display
            FROM AIR_QUALITY.SILVER.PA_HOURLY WHERE is_eligible;

CREATE OR REPLACE VIEW AIR_QUALITY.SILVER.AIRNOW_CHICAGO_HOURLY AS
            SELECT *,CONVERT_TIMEZONE('UTC','America/Chicago',observed_hour_utc) AS chicago_hour
            FROM AIR_QUALITY.SILVER.AIRNOW_HOURLY WHERE is_in_study_area;

CREATE OR REPLACE VIEW AIR_QUALITY.SILVER.EPA_CHICAGO_ANALYSIS AS
            SELECT *,site_sk='0' OR monitor_sk='0' AS dimension_history_unknown
            FROM AIR_QUALITY.ANALYTICS.CHICAGO_EPA_HOURLY;

CREATE OR REPLACE VIEW AIR_QUALITY.SILVER.PA_RECORD_REJECTIONS AS
            SELECT r.record_id,r.snapshot_id,r.source_uri,r.source_generation,r.payload:parse_errors AS parse_errors
            FROM AIR_QUALITY.BRONZE.LIVE_RECORD r WHERE source='purpleair' AND record_type='observation'
            AND (payload:sensor_id IS NULL OR payload:report_ts_utc IS NULL);

GRANT SELECT ON ALL VIEWS IN SCHEMA AIR_QUALITY.SILVER TO ROLE AQ_LIVE_LOADER;

GRANT SELECT ON ALL VIEWS IN SCHEMA AIR_QUALITY.SILVER TO ROLE AQ_LOADER;
