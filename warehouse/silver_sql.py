# SQL expressions retain their logical grouping across generated statements.
# ruff: noqa: E501
"""Native Snowflake transformations; original evidence stays in Bronze."""

from warehouse.sql import literal

COMMON = {
    "method_version": "VARCHAR",
    "row_hash": "VARCHAR",
    "processed_at_utc": "TIMESTAMP_NTZ(6)",
}
PA_REPORT = {
    "sensor_id": "NUMBER",
    "report_ts_utc": "TIMESTAMP_NTZ(6)",
    "cohort": "VARCHAR",
    "source_record_id": "VARCHAR",
    "snapshot_id": "VARCHAR",
    "source_uri": "VARCHAR",
    "source_generation": "VARCHAR",
    "response_ts_utc": "TIMESTAMP_NTZ(6)",
    "first_retrieved_at_utc": "TIMESTAMP_NTZ(6)",
    "last_retrieved_at_utc": "TIMESTAMP_NTZ(6)",
    "retrieval_count": "NUMBER",
    "measurement_variants": "NUMBER",
    "latitude": "DOUBLE",
    "longitude": "DOUBLE",
    "is_outdoor": "BOOLEAN",
    "pm25_cf1_a": "DOUBLE",
    "pm25_cf1_b": "DOUBLE",
    "humidity_pct": "DOUBLE",
    "report_age_seconds": "NUMBER",
    "quality_flags": "ARRAY",
    "is_usable": "BOOLEAN",
    **COMMON,
}
PA_HOURLY = {
    "sensor_id": "NUMBER",
    "observed_hour_utc": "TIMESTAMP_NTZ(6)",
    "cohort": "VARCHAR",
    "report_count": "NUMBER",
    "valid_report_count": "NUMBER",
    "valid_bins": "NUMBER",
    "sample_span_minutes": "DOUBLE",
    "expected_reports": "NUMBER",
    "sample_completeness": "DOUBLE",
    "window_closed": "BOOLEAN",
    "missing_humidity_count": "NUMBER",
    "bad_channel_count": "NUMBER",
    "stale_count": "NUMBER",
    "project_ab_count": "NUMBER",
    "conflicting_count": "NUMBER",
    "raw_mean_all_reports": "DOUBLE",
    "pm25_cf1_mean": "DOUBLE",
    "humidity_mean": "DOUBLE",
    "channel_a_mean": "DOUBLE",
    "channel_b_mean": "DOUBLE",
    "epa_ab_disagreement": "BOOLEAN",
    "correction_candidate": "DOUBLE",
    "pm25_corrected": "DOUBLE",
    "corrected_is_negative": "BOOLEAN",
    "quality_flags": "ARRAY",
    "is_eligible": "BOOLEAN",
    "source_record_ids": "ARRAY",
    **COMMON,
}
AIRNOW_HOURLY = {
    "airnow_site_id": "VARCHAR",
    "pollutant": "VARCHAR",
    "observed_hour_utc": "TIMESTAMP_NTZ(6)",
    "source_snapshot_id": "VARCHAR",
    "source_record_id": "VARCHAR",
    "last_observed_record_id": "VARCHAR",
    "source_uri": "VARCHAR",
    "source_generation": "VARCHAR",
    "source_retrieved_at_utc": "TIMESTAMP_NTZ(6)",
    "time_basis": "VARCHAR",
    "latitude": "DOUBLE",
    "longitude": "DOUBLE",
    "country_code": "VARCHAR",
    "site_name": "VARCHAR",
    "is_in_study_area": "BOOLEAN",
    "snapshot_key_rows": "NUMBER",
    "observed_snapshot_count": "NUMBER",
    "value_variants": "NUMBER",
    "concentration_raw": "DOUBLE",
    "unit_raw": "VARCHAR",
    "concentration_standard": "DOUBLE",
    "unit_standard": "VARCHAR",
    "aqi": "DOUBLE",
    "observation_status": "VARCHAR",
    "is_withdrawn": "BOOLEAN",
    "concentration_usable": "BOOLEAN",
    "aqi_usable": "BOOLEAN",
    "is_preliminary": "BOOLEAN",
    "quality_flags": "ARRAY",
    **COMMON,
}
AIRNOW_HOUR_STATUS = {
    "observed_hour_utc": "TIMESTAMP_NTZ(6)",
    "source_snapshot_id": "VARCHAR",
    "selected_retrieval_utc": "TIMESTAMP_NTZ(6)",
    "latest_seen_retrieval_utc": "TIMESTAMP_NTZ(6)",
    "complete_snapshots": "NUMBER",
    "excluded_snapshots": "NUMBER",
    "newer_excluded_snapshot": "BOOLEAN",
    **COMMON,
}
TABLES = {
    "PA_REPORT": PA_REPORT,
    "PA_HOURLY": PA_HOURLY,
    "AIRNOW_HOURLY": AIRNOW_HOURLY,
    "AIRNOW_HOUR_STATUS": AIRNOW_HOUR_STATUS,
}
KEYS = {
    "PA_REPORT": ("sensor_id", "report_ts_utc"),
    "PA_HOURLY": ("sensor_id", "observed_hour_utc"),
    "AIRNOW_HOURLY": ("airnow_site_id", "pollutant", "observed_hour_utc"),
    "AIRNOW_HOUR_STATUS": ("observed_hour_utc",),
}


def table_ddl(schema):
    return [
        f"CREATE TABLE IF NOT EXISTS {schema}.{name} ("
        + ",".join(f"{c} {t}" for c, t in columns.items())
        + ")"
        for name, columns in TABLES.items()
    ]


def stage(name, query, version, as_of):
    columns = [c for c in TABLES[name] if c not in COMMON]
    projection = ",".join(columns)
    return f"""CREATE OR REPLACE TEMP TABLE STAGE_{name} AS
        SELECT {projection},{literal(version)} AS method_version,
        SHA2(TO_JSON(ARRAY_CONSTRUCT({projection},{literal(version)})),256) AS row_hash,
        {literal(as_of)}::TIMESTAMP_NTZ AS processed_at_utc FROM ({query})"""


def merge(schema, name):
    columns = list(TABLES[name])
    on = " AND ".join(f"t.{k}=s.{k}" for k in KEYS[name])
    update = ",".join(f"{c}=s.{c}" for c in columns if c not in KEYS[name])
    return f"""MERGE INTO {schema}.{name} t USING STAGE_{name} s ON {on}
        WHEN MATCHED AND t.row_hash<>s.row_hash THEN UPDATE SET {update}
        WHEN NOT MATCHED THEN INSERT ({",".join(columns)}) VALUES ({",".join("s." + c for c in columns)})"""


def correction_sql(pm="pm25_cf1_mean", rh="humidity_mean"):
    linear = f"(0.524*{pm}-0.0862*{rh}+5.75)"
    quadratic = f"(0.000421*{pm}*{pm}+0.392*{pm}+3.44)"
    weight = f"(0.0244*{pm}-13.9)"
    return f"CASE WHEN {pm}<570 THEN {linear} WHEN {pm}<611 THEN {weight}*{quadratic}+(1-{weight})*{linear} ELSE {quadratic} END"


def preparations(bronze, silver, strategy, version, as_of):
    pa, qc = strategy["purpleair"], strategy["quality"]
    start, end = literal(pa["planned_first_poll_utc"]), literal(pa["stop_after_utc"])
    ids = ",".join(str(int(x)) for x in pa["sensor_ids"])
    campaign = f"sensor_id IN ({ids}) AND report_ts_utc>={start}::TIMESTAMP_NTZ AND report_ts_utc<{end}::TIMESTAMP_NTZ"
    hour_campaign = f"h.sensor_id IN ({ids}) AND h.observed_hour_utc>={start}::TIMESTAMP_NTZ AND h.observed_hour_utc<{end}::TIMESTAMP_NTZ"
    statements = [
        (
            "scope",
            f"CREATE OR REPLACE TEMP TABLE SCOPE_BATCH AS SELECT * FROM {bronze}.LIVE_LOAD_BATCH",
        ),
        (
            "new_batches",
            f"""CREATE OR REPLACE TEMP TABLE NEW_BATCH AS SELECT b.* FROM SCOPE_BATCH b
            LEFT JOIN {silver}.PROCESSED_BATCH p ON b.batch=p.batch
            WHERE p.batch IS NULL OR p.method_version<>{literal(version)}""",
        ),
        (
            "new_records",
            f"""CREATE OR REPLACE TEMP VIEW NEW_RECORD AS SELECT r.* FROM {bronze}.LIVE_RECORD r JOIN NEW_BATCH b ON r.first_load_batch=b.batch""",
        ),
        (
            "pa_keys",
            """CREATE OR REPLACE TEMP TABLE PA_KEYS AS SELECT DISTINCT
            payload:sensor_id::NUMBER AS sensor_id,payload:report_ts_utc::TIMESTAMP_NTZ AS report_ts_utc
            FROM NEW_RECORD WHERE source='purpleair' AND record_type='observation'
            AND sensor_id IS NOT NULL AND report_ts_utc IS NOT NULL""",
        ),
        (
            "pa_observations",
            f"""CREATE OR REPLACE TEMP TABLE PA_OBS AS SELECT p.*,
            z.payload:parse_complete::BOOLEAN AS snapshot_complete
            FROM {bronze}.PURPLEAIR_READING p JOIN PA_KEYS k USING(sensor_id,report_ts_utc)
            JOIN {bronze}.LIVE_RECORD r ON p.record_id=r.record_id
            JOIN SCOPE_BATCH b ON r.first_load_batch=b.batch
            JOIN {bronze}.LIVE_RECORD z ON p.snapshot_id=z.snapshot_id AND z.record_type='snapshot'""",
        ),
    ]
    report_query = f"""WITH stats AS (
        SELECT sensor_id,report_ts_utc,COUNT(*) AS retrieval_count,
        COUNT(DISTINCT HASH(pm25_cf1_a,pm25_cf1_b,humidity_pct,latitude,longitude,is_outdoor)) AS measurement_variants,
        MIN(retrieved_at_utc) AS first_retrieved_at_utc,MAX(retrieved_at_utc) AS last_retrieved_at_utc
        FROM PA_OBS GROUP BY 1,2), canonical AS (
        SELECT * FROM PA_OBS QUALIFY ROW_NUMBER() OVER(PARTITION BY sensor_id,report_ts_utc
            ORDER BY response_ts_utc NULLS LAST,retrieved_at_utc,record_id)=1), flags AS (
        SELECT p.sensor_id,p.report_ts_utc,
        CASE WHEN {campaign} THEN 'campaign_3min' WHEN report_ts_utc<{start}::TIMESTAMP_NTZ THEN 'prior_trial' ELSE 'outside_campaign_cohort' END AS cohort,
        p.record_id AS source_record_id,p.snapshot_id,p.source_uri,p.source_generation,p.response_ts_utc,
        s.first_retrieved_at_utc,s.last_retrieved_at_utc,s.retrieval_count,s.measurement_variants,
        p.latitude,p.longitude,p.is_outdoor,p.pm25_cf1_a,p.pm25_cf1_b,p.humidity_pct,
        DATEDIFF('second',p.report_ts_utc,p.response_ts_utc) AS report_age_seconds,
        ARRAY_CONSTRUCT_COMPACT(
          IFF(NOT COALESCE(snapshot_complete,FALSE),'incomplete_snapshot',NULL),
          IFF(ARRAY_SIZE(parse_errors)>0,'source_parse_error',NULL),
          IFF(pm25_cf1_a IS NULL OR pm25_cf1_b IS NULL,'missing_channel',NULL),
          IFF(pm25_cf1_a<0 OR pm25_cf1_b<0,'negative_channel',NULL),
          IFF(humidity_pct IS NULL,'missing_humidity',NULL),
          IFF(humidity_pct NOT BETWEEN 0 AND 100,'invalid_humidity',NULL),
          IFF(NOT COALESCE(is_outdoor,FALSE),'not_confirmed_outdoor',NULL),
          IFF(report_age_seconds IS NULL OR report_age_seconds NOT BETWEEN 0 AND {int(qc["maximum_age_seconds"])},'stale_or_invalid_clock',NULL),
          IFF(p.report_ts_utc>p.retrieved_at_utc OR p.response_ts_utc>DATEADD('minute',5,p.retrieved_at_utc),'retrieval_clock_error',NULL),
          IFF(s.measurement_variants>1,'conflicting_duplicate',NULL),
          IFF(ABS(pm25_cf1_a-pm25_cf1_b)>GREATEST(5,0.2*(pm25_cf1_a+pm25_cf1_b)/2),'project_ab_disagreement',NULL)
        ) AS quality_flags FROM canonical p JOIN stats s USING(sensor_id,report_ts_utc))
        SELECT *,ARRAY_SIZE(quality_flags)=0 AS is_usable FROM flags"""
    statements += [
        ("pa_reports", stage("PA_REPORT", report_query, version, as_of)),
        (
            "pa_all",
            f"""CREATE OR REPLACE TEMP VIEW PA_ALL AS SELECT * FROM STAGE_PA_REPORT UNION ALL
            SELECT p.* FROM {silver}.PA_REPORT p WHERE NOT EXISTS
            (SELECT 1 FROM PA_KEYS k WHERE k.sensor_id=p.sensor_id AND k.report_ts_utc=p.report_ts_utc)""",
        ),
        (
            "pa_hours",
            f"""CREATE OR REPLACE TEMP TABLE PA_HOURS AS
            SELECT DISTINCT sensor_id,DATE_TRUNC('hour',report_ts_utc) AS observed_hour_utc FROM PA_KEYS
            UNION SELECT v.column1::NUMBER AS sensor_id,t.hour_utc FROM (VALUES {",".join("(" + str(int(x)) + ")" for x in pa["sensor_ids"])}) v
            CROSS JOIN (SELECT DATEADD('hour',ROW_NUMBER() OVER(ORDER BY SEQ4())-1,{start}::TIMESTAMP_NTZ) AS hour_utc
                FROM TABLE(GENERATOR(ROWCOUNT=>1000))) t
            WHERE t.hour_utc<{end}::TIMESTAMP_NTZ AND t.hour_utc<=DATE_TRUNC('hour',{literal(as_of)}::TIMESTAMP_NTZ)""",
        ),
    ]
    hour_query = f"""WITH agg AS (
        SELECT h.sensor_id,h.observed_hour_utc,
        IFF({hour_campaign},'campaign_3min',COALESCE(MAX(p.cohort),'outside_campaign_cohort')) AS cohort,
        COUNT(p.sensor_id) AS report_count,COALESCE(COUNT_IF(p.is_usable),0) AS valid_report_count,
        COUNT(DISTINCT IFF(p.is_usable,FLOOR(DATE_PART('epoch_second',p.response_ts_utc)/180),NULL)) AS valid_bins,
        COALESCE(DATEDIFF('second',MIN(IFF(p.is_usable,p.report_ts_utc,NULL)),MAX(IFF(p.is_usable,p.report_ts_utc,NULL)))/60.0,0) AS sample_span_minutes,
        IFF({hour_campaign},20,NULL) AS expected_reports,
        LEAST(1,valid_bins/NULLIF(expected_reports,0)::DOUBLE) AS sample_completeness,
        DATEADD('hour',1,h.observed_hour_utc)<={literal(as_of)}::TIMESTAMP_NTZ AS window_closed,
        COALESCE(COUNT_IF(ARRAY_CONTAINS('missing_humidity'::VARIANT,p.quality_flags) OR ARRAY_CONTAINS('invalid_humidity'::VARIANT,p.quality_flags)),0) AS missing_humidity_count,
        COALESCE(COUNT_IF(ARRAY_CONTAINS('missing_channel'::VARIANT,p.quality_flags) OR ARRAY_CONTAINS('negative_channel'::VARIANT,p.quality_flags)),0) AS bad_channel_count,
        COALESCE(COUNT_IF(ARRAY_CONTAINS('stale_or_invalid_clock'::VARIANT,p.quality_flags)),0) AS stale_count,
        COALESCE(COUNT_IF(ARRAY_CONTAINS('project_ab_disagreement'::VARIANT,p.quality_flags)),0) AS project_ab_count,
        COALESCE(COUNT_IF(ARRAY_CONTAINS('conflicting_duplicate'::VARIANT,p.quality_flags)),0) AS conflicting_count,
        AVG((p.pm25_cf1_a::NUMBER(30,8)+p.pm25_cf1_b::NUMBER(30,8))/2) AS raw_mean_all_reports,
        AVG(IFF(p.is_usable,(p.pm25_cf1_a::NUMBER(30,8)+p.pm25_cf1_b::NUMBER(30,8))/2,NULL)) AS pm25_cf1_mean,
        AVG(IFF(p.is_usable,p.humidity_pct::NUMBER(30,8),NULL)) AS humidity_mean,
        AVG(IFF(p.is_usable,p.pm25_cf1_a::NUMBER(30,8),NULL)) AS channel_a_mean,
        AVG(IFF(p.is_usable,p.pm25_cf1_b::NUMBER(30,8),NULL)) AS channel_b_mean,
        COALESCE(ABS(channel_a_mean-channel_b_mean)>=5 AND
          ABS(channel_a_mean-channel_b_mean)/NULLIF((channel_a_mean+channel_b_mean)/2,0)>=0.70,FALSE) AS epa_ab_disagreement,
        ARRAY_AGG(IFF(p.is_usable,p.source_record_id,NULL)) WITHIN GROUP(ORDER BY p.source_record_id) AS source_record_ids
        FROM PA_HOURS h LEFT JOIN PA_ALL p ON h.sensor_id=p.sensor_id
            AND h.observed_hour_utc=DATE_TRUNC('hour',p.report_ts_utc) GROUP BY 1,2), flags AS (
        SELECT *,ARRAY_CONSTRUCT_COMPACT(
          IFF(cohort<>'campaign_3min','unsupported_sampling_regime',NULL),
          IFF(valid_report_count=0,'no_valid_reports',NULL),
          IFF(cohort='campaign_3min' AND valid_report_count<{int(qc["minimum_distinct_samples_per_hour"])},'too_few_reports',NULL),
          IFF(cohort='campaign_3min' AND valid_bins<{int(qc["minimum_distinct_sample_bins"])},'too_few_bins',NULL),
          IFF(cohort='campaign_3min' AND sample_span_minutes<{int(qc["minimum_sample_span_minutes"])},'short_sample_span',NULL),
          IFF(NOT window_closed,'hour_not_closed',NULL),
          IFF(epa_ab_disagreement,'epa_hourly_ab_disagreement',NULL)) AS quality_flags,
          {correction_sql()} AS correction_candidate FROM agg)
        SELECT *,ARRAY_SIZE(quality_flags)=0 AS is_eligible,
          IFF(is_eligible,correction_candidate,NULL) AS pm25_corrected,
          COALESCE(pm25_corrected<0,FALSE) AS corrected_is_negative FROM flags"""
    statements += [("pa_hourly", stage("PA_HOURLY", hour_query, version, as_of))]
    statements += airnow_preparations(bronze, silver, version, as_of)
    return statements


def airnow_preparations(bronze, silver, version, as_of):
    statements = [
        (
            "air_hours",
            """CREATE OR REPLACE TEMP TABLE AIR_HOURS AS SELECT DISTINCT
            payload:snapshot_hour_utc::TIMESTAMP_NTZ AS observed_hour_utc FROM NEW_RECORD
            WHERE source='airnow' AND record_type='snapshot' AND observed_hour_utc IS NOT NULL""",
        ),
        (
            "air_snapshots",
            f"""CREATE OR REPLACE TEMP TABLE AIR_SNAPSHOTS AS SELECT s.*,
            s.snapshot_hour_utc AS observed_hour_utc,
            COALESCE(s.framing_complete AND s.raw_row_count>0,FALSE) AS eligible_snapshot
            FROM {bronze}.LIVE_SNAPSHOT s JOIN AIR_HOURS h ON s.snapshot_hour_utc=h.observed_hour_utc
            JOIN {bronze}.LIVE_RECORD r ON s.snapshot_id=r.snapshot_id AND r.record_type='snapshot'
            JOIN SCOPE_BATCH b ON r.first_load_batch=b.batch WHERE s.source='airnow'""",
        ),
        (
            "air_choice",
            """CREATE OR REPLACE TEMP TABLE AIR_CHOICE AS SELECT * FROM AIR_SNAPSHOTS
            WHERE eligible_snapshot QUALIFY ROW_NUMBER() OVER(PARTITION BY observed_hour_utc
            ORDER BY retrieved_at_utc DESC,TRY_TO_NUMBER(source_generation) DESC,snapshot_id DESC)=1""",
        ),
        (
            "air_known",
            f"""CREATE OR REPLACE TEMP TABLE AIR_KNOWN AS
            SELECT a.airnow_site_id,a.pollutant,s.observed_hour_utc
            FROM {bronze}.AIRNOW_OBS a JOIN AIR_SNAPSHOTS s ON a.snapshot_id=s.snapshot_id
            WHERE s.eligible_snapshot AND NULLIF(TRIM(a.airnow_site_id),'') IS NOT NULL
            AND a.latitude BETWEEN 41.3 AND 42.5 AND a.longitude BETWEEN -88.5 AND -87.0
            AND UPPER(a.raw_record:COUNTRYCODE::VARCHAR)='US'
            UNION SELECT airnow_site_id,pollutant,observed_hour_utc FROM {silver}.AIRNOW_HOURLY JOIN AIR_HOURS USING(observed_hour_utc)""",
        ),
        (
            "air_history",
            f"""CREATE OR REPLACE TEMP TABLE AIR_HISTORY AS SELECT a.*,
            s.observed_hour_utc,UPPER(a.raw_record:COUNTRYCODE::VARCHAR) AS country_code,
            a.raw_record:SITENAME::VARCHAR AS site_name
            FROM {bronze}.AIRNOW_OBS a JOIN AIR_SNAPSHOTS s ON a.snapshot_id=s.snapshot_id
            JOIN AIR_KNOWN k ON a.airnow_site_id=k.airnow_site_id AND a.pollutant=k.pollutant
                AND s.observed_hour_utc=k.observed_hour_utc
            WHERE s.eligible_snapshot""",
        ),
        (
            "air_recent_metadata",
            """CREATE OR REPLACE TEMP TABLE AIR_RECENT_METADATA AS SELECT a.* FROM AIR_HISTORY a
            JOIN AIR_KNOWN k USING(airnow_site_id,pollutant,observed_hour_utc)
            QUALIFY ROW_NUMBER() OVER(PARTITION BY a.airnow_site_id,a.pollutant,a.observed_hour_utc
                ORDER BY a.retrieved_at_utc DESC,a.snapshot_id DESC,a.source_row_number)=1""",
        ),
        (
            "air_values",
            """CREATE OR REPLACE TEMP TABLE AIR_VALUES AS SELECT a.*,
            COUNT(*) OVER(PARTITION BY a.airnow_site_id,a.pollutant,a.observed_hour_utc) AS snapshot_key_rows
            FROM AIR_HISTORY a JOIN AIR_CHOICE s ON a.snapshot_id=s.snapshot_id
            JOIN AIR_KNOWN k ON a.airnow_site_id=k.airnow_site_id AND a.pollutant=k.pollutant AND a.observed_hour_utc=k.observed_hour_utc
            QUALIFY ROW_NUMBER() OVER(PARTITION BY a.airnow_site_id,a.pollutant,a.observed_hour_utc ORDER BY a.source_row_number,a.record_id)=1""",
        ),
    ]
    query = """WITH history AS (
        SELECT airnow_site_id,pollutant,observed_hour_utc,COUNT(DISTINCT snapshot_id) AS observed_snapshot_count,
        COUNT(DISTINCT HASH(concentration,concentration_unit,aqi)) AS value_variants,
        BOOLOR_AGG(concentration IS NOT NULL OR aqi IS NOT NULL) AS ever_reported FROM AIR_HISTORY GROUP BY 1,2,3), joined AS (
        SELECT k.airnow_site_id,k.pollutant,k.observed_hour_utc,
        s.snapshot_id AS source_snapshot_id,v.record_id AS source_record_id,m.record_id AS last_observed_record_id,
        s.source_uri,s.source_generation,s.retrieved_at_utc AS source_retrieved_at_utc,s.time_basis,
        IFF(v.record_id IS NULL,m.latitude,v.latitude) AS latitude,
        IFF(v.record_id IS NULL,m.longitude,v.longitude) AS longitude,
        IFF(v.record_id IS NULL,m.country_code,v.country_code) AS country_code,
        IFF(v.record_id IS NULL,m.site_name,v.site_name) AS site_name,
        COALESCE(IFF(v.record_id IS NULL,m.latitude,v.latitude) BETWEEN 41.3 AND 42.5
            AND IFF(v.record_id IS NULL,m.longitude,v.longitude) BETWEEN -88.5 AND -87.0
            AND IFF(v.record_id IS NULL,m.country_code,v.country_code)='US',FALSE) AS is_in_study_area,
        COALESCE(v.snapshot_key_rows,0) AS snapshot_key_rows,
        COALESCE(h.observed_snapshot_count,0) AS observed_snapshot_count,COALESCE(h.value_variants,0) AS value_variants,
        v.concentration AS concentration_raw,NULLIF(UPPER(TRIM(v.concentration_unit)),'') AS unit_raw,v.aqi,
        CASE WHEN k.pollutant IN ('PM25','PM10') AND unit_raw='UG/M3' THEN 'ug/m3'
             WHEN k.pollutant IN ('CO','NO2','SO2','OZONE') AND unit_raw IN ('PPB','PPM') THEN 'ppb' END AS unit_standard,
        IFF(unit_standard IS NOT NULL,IFF(unit_raw='PPM',1000*v.concentration,v.concentration),NULL) AS concentration_standard,
        CASE WHEN v.record_id IS NULL THEN 'site_absent'
             WHEN v.concentration IS NULL AND v.aqi IS NULL AND h.ever_reported THEN 'withdrawn_value'
             WHEN v.concentration IS NULL AND v.aqi IS NULL THEN 'blank_slot'
             WHEN v.concentration IS NULL THEN 'aqi_only' ELSE 'present' END AS observation_status,
        observation_status IN ('site_absent','withdrawn_value') AS is_withdrawn,
        ARRAY_CONSTRUCT_COMPACT(
          IFF(v.record_id IS NULL,'site_absent',NULL),
          IFF(v.concentration IS NULL,'no_concentration',NULL),
          IFF(v.concentration<0,'negative_concentration',NULL),
          IFF(v.concentration IS NOT NULL AND unit_standard IS NULL,'unknown_unit',NULL),
          IFF(v.snapshot_key_rows>1,'duplicate_snapshot_key',NULL),
          IFF(v.record_id IS NOT NULL AND (v.observed_at_utc IS NULL OR v.observed_at_utc<>k.observed_hour_utc),'observation_hour_mismatch',NULL),
          IFF(ARRAY_SIZE(v.parse_errors)>0,'source_parse_error',NULL),
          IFF(NOT REGEXP_LIKE(k.airnow_site_id,'([0-9]{9}|[0-9]{12})'),'invalid_site_id',NULL),
          IFF(NOT is_in_study_area,'outside_study_area',NULL)
        ) AS quality_flags,
        COALESCE(v.aqi>=0 AND v.aqi=FLOOR(v.aqi) AND v.snapshot_key_rows=1
            AND v.observed_at_utc=k.observed_hour_utc AND is_in_study_area
            AND NOT ARRAY_CONTAINS('invalid_aqi'::VARIANT,v.parse_errors),FALSE) AS aqi_usable
        FROM AIR_KNOWN k JOIN AIR_CHOICE s USING(observed_hour_utc)
        LEFT JOIN AIR_VALUES v ON k.airnow_site_id=v.airnow_site_id AND k.pollutant=v.pollutant AND k.observed_hour_utc=v.observed_hour_utc
        LEFT JOIN AIR_RECENT_METADATA m ON k.airnow_site_id=m.airnow_site_id AND k.pollutant=m.pollutant AND k.observed_hour_utc=m.observed_hour_utc
        LEFT JOIN history h ON k.airnow_site_id=h.airnow_site_id AND k.pollutant=h.pollutant AND k.observed_hour_utc=h.observed_hour_utc)
        SELECT *,ARRAY_SIZE(quality_flags)=0 AS concentration_usable,TRUE AS is_preliminary FROM joined"""
    status = """SELECT h.observed_hour_utc,s.snapshot_id AS source_snapshot_id,
        s.retrieved_at_utc AS selected_retrieval_utc,MAX(a.retrieved_at_utc) AS latest_seen_retrieval_utc,
        COALESCE(COUNT_IF(a.eligible_snapshot),0) AS complete_snapshots,
        COALESCE(COUNT_IF(NOT a.eligible_snapshot),0) AS excluded_snapshots,
        COALESCE(latest_seen_retrieval_utc>selected_retrieval_utc OR selected_retrieval_utc IS NULL,FALSE) AS newer_excluded_snapshot
        FROM AIR_HOURS h LEFT JOIN AIR_CHOICE s USING(observed_hour_utc)
        LEFT JOIN AIR_SNAPSHOTS a USING(observed_hour_utc) GROUP BY 1,2,3"""
    return statements + [
        ("airnow_hourly", stage("AIRNOW_HOURLY", query, version, as_of)),
        ("airnow_status", stage("AIRNOW_HOUR_STATUS", status, version, as_of)),
    ]
