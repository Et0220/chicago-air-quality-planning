-- Standalone S14 bootstrap, run with ACCOUNTADMIN after reviewing these grants.
CREATE WAREHOUSE IF NOT EXISTS {{warehouse}}
    WAREHOUSE_SIZE = XSMALL AUTO_SUSPEND = 60 AUTO_RESUME = TRUE
    INITIALLY_SUSPENDED = TRUE MAX_CLUSTER_COUNT = 1
    STATEMENT_TIMEOUT_IN_SECONDS = 600;
CREATE DATABASE IF NOT EXISTS {{database}};
CREATE SCHEMA IF NOT EXISTS {{database}}.{{schema}};
CREATE ROLE IF NOT EXISTS AQ_LIVE_LOADER;
GRANT USAGE ON WAREHOUSE {{warehouse}} TO ROLE AQ_LIVE_LOADER;
GRANT USAGE ON DATABASE {{database}} TO ROLE AQ_LIVE_LOADER;
GRANT USAGE, CREATE TABLE ON SCHEMA {{database}}.{{schema}} TO ROLE AQ_LIVE_LOADER;
USE WAREHOUSE {{warehouse}};
USE DATABASE {{database}};
USE SCHEMA {{schema}};
CREATE STORAGE INTEGRATION IF NOT EXISTS AQ_LIVE_GCS_READ
    TYPE = EXTERNAL_STAGE STORAGE_PROVIDER = GCS ENABLED = TRUE
    STORAGE_ALLOWED_LOCATIONS = ('gcs://{{bucket}}/staging/live/bronze/');
CREATE STAGE IF NOT EXISTS LIVE_BRONZE_STAGE
    URL = 'gcs://{{bucket}}/staging/live/bronze/'
    STORAGE_INTEGRATION = AQ_LIVE_GCS_READ
    FILE_FORMAT = (TYPE = PARQUET USE_LOGICAL_TYPE = TRUE);

-- Identity includes retrieval snapshot and physical record ordinal. Source
-- duplicates and revision events remain visible; only delivery retries collapse.
CREATE TABLE IF NOT EXISTS LIVE_RECORD (
    record_id VARCHAR NOT NULL,
    snapshot_id VARCHAR NOT NULL,
    source VARCHAR NOT NULL,
    record_type VARCHAR NOT NULL,
    source_uri VARCHAR NOT NULL,
    source_generation VARCHAR NOT NULL,
    source_row_number NUMBER NOT NULL,
    retrieved_at_utc TIMESTAMP_NTZ(6),
    payload VARIANT NOT NULL,
    payload_hash VARCHAR NOT NULL,
    parquet_uri VARCHAR NOT NULL,
    parquet_generation VARCHAR NOT NULL,
    first_load_batch VARCHAR NOT NULL,
    loaded_at_utc TIMESTAMP_NTZ DEFAULT SYSDATE(),
    PRIMARY KEY (record_id)
);
CREATE TABLE IF NOT EXISTS LIVE_LOAD_BATCH (
    batch VARCHAR NOT NULL,
    commit_sha256 VARCHAR NOT NULL,
    commit_generation VARCHAR NOT NULL,
    row_count NUMBER NOT NULL,
    loaded_at_utc TIMESTAMP_NTZ DEFAULT SYSDATE(),
    PRIMARY KEY (batch)
);

CREATE OR REPLACE VIEW PURPLEAIR_READING AS SELECT
    record_id, snapshot_id, source_uri, source_generation, source_row_number,
    retrieved_at_utc, payload:time_basis::VARCHAR AS time_basis,
    payload:sensor_id::NUMBER AS sensor_id,
    payload:report_ts_utc::TIMESTAMP_NTZ(6) AS report_ts_utc,
    payload:response_ts_utc::TIMESTAMP_NTZ(6) AS response_ts_utc,
    payload:latitude::DOUBLE AS latitude, payload:longitude::DOUBLE AS longitude,
    payload:is_outdoor::BOOLEAN AS is_outdoor,
    payload:pm25_cf1_a::DOUBLE AS pm25_cf1_a,
    payload:pm25_cf1_b::DOUBLE AS pm25_cf1_b,
    payload:humidity_pct::DOUBLE AS humidity_pct,
    payload:parse_errors::ARRAY AS parse_errors,
    PARSE_JSON(payload:raw_record_json::VARCHAR) AS raw_record,
    loaded_at_utc
FROM LIVE_RECORD WHERE source='purpleair' AND record_type='observation';

CREATE OR REPLACE VIEW AIRNOW_OBS AS SELECT
    record_id, snapshot_id, source_uri, source_generation, source_row_number,
    retrieved_at_utc, payload:time_basis::VARCHAR AS time_basis,
    payload:receipt_uri::VARCHAR AS receipt_uri,
    payload:airnow_site_id::VARCHAR AS airnow_site_id,
    payload:pollutant::VARCHAR AS pollutant,
    payload:observed_at_utc::TIMESTAMP_NTZ(6) AS observed_at_utc,
    payload:snapshot_hour_utc::TIMESTAMP_NTZ(6) AS snapshot_hour_utc,
    payload:concentration::DOUBLE AS concentration,
    payload:concentration_unit::VARCHAR AS concentration_unit,
    payload:aqi::DOUBLE AS aqi,
    payload:latitude::DOUBLE AS latitude, payload:longitude::DOUBLE AS longitude,
    payload:parse_errors::ARRAY AS parse_errors,
    PARSE_JSON(payload:raw_record_json::VARCHAR) AS raw_record,
    TRUE AS is_preliminary, loaded_at_utc
FROM LIVE_RECORD WHERE source='airnow' AND record_type='observation';

CREATE OR REPLACE VIEW LIVE_SNAPSHOT AS SELECT
    snapshot_id, source, source_uri, source_generation, retrieved_at_utc,
    payload:time_basis::VARCHAR AS time_basis,
    payload:receipt_uri::VARCHAR AS receipt_uri,
    payload:snapshot_hour_utc::TIMESTAMP_NTZ(6) AS snapshot_hour_utc,
    payload:raw_row_count::NUMBER AS raw_row_count,
    payload:observation_count::NUMBER AS observation_count,
    payload:exception_count::NUMBER AS exception_count,
    payload:parse_complete::BOOLEAN AS framing_complete,
    loaded_at_utc
FROM LIVE_RECORD WHERE record_type='snapshot';

CREATE OR REPLACE VIEW LIVE_EXCEPTION AS SELECT * FROM LIVE_RECORD
WHERE record_type='exception' OR ARRAY_SIZE(payload:parse_errors::ARRAY) > 0;

GRANT USAGE ON STAGE LIVE_BRONZE_STAGE TO ROLE AQ_LIVE_LOADER;
GRANT SELECT, INSERT ON TABLE LIVE_RECORD TO ROLE AQ_LIVE_LOADER;
GRANT SELECT, INSERT ON TABLE LIVE_LOAD_BATCH TO ROLE AQ_LIVE_LOADER;
GRANT SELECT ON ALL VIEWS IN SCHEMA {{database}}.{{schema}} TO ROLE AQ_LIVE_LOADER;
SET aq_live_user = (SELECT '"' || REPLACE(CURRENT_USER(), '"', '""') || '"');
GRANT ROLE AQ_LIVE_LOADER TO USER IDENTIFIER($aq_live_user);
