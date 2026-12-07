# SQL expressions retain their logical grouping across generated statements.
# ruff: noqa: E501
"""Reproducible source-grain profiling before Silver filtering."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import yaml

from warehouse.connection import connect, environment, settings

ROOT = Path(__file__).resolve().parents[1]


def rows(cur, sql):
    cur.execute(sql)
    names = [c[0].lower() for c in cur.description]
    return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]


def profile():
    environment()
    strategy = yaml.safe_load((ROOT / "config/collection_strategy.yaml").read_text())
    ids = ",".join(str(int(v)) for v in strategy["purpleair"]["sensor_ids"])
    start = strategy["purpleair"]["planned_first_poll_utc"]
    end = strategy["purpleair"]["stop_after_utc"]
    report = {"profiled_at_utc": datetime.now(UTC).isoformat(), "query_ids": {}}
    config = {**settings(), "role": "AQ_LIVE_LOADER", "schema": "BRONZE"}
    with connect(config) as conn, conn.cursor() as cur:
        cur.execute("CREATE TEMP TABLE DQ_BATCHES AS SELECT * FROM LIVE_LOAD_BATCH")
        cur.execute("""CREATE TEMP VIEW DQ_RECORD AS SELECT r.* FROM LIVE_RECORD r
            JOIN DQ_BATCHES b ON r.first_load_batch=b.batch""")
        cur.execute(f"""CREATE TEMP TABLE DQ_PA AS SELECT p.*,
            CASE WHEN report_ts_utc >= '{start}'::TIMESTAMP_NTZ
                AND report_ts_utc < '{end}'::TIMESTAMP_NTZ
                AND sensor_id IN ({ids}) THEN 'campaign_3min'
                WHEN report_ts_utc < '{start}'::TIMESTAMP_NTZ THEN 'prior_trial'
                ELSE 'outside_campaign_cohort' END AS cohort,
            DATEDIFF('second',report_ts_utc,response_ts_utc) AS report_age_seconds,
            ABS(pm25_cf1_a-pm25_cf1_b) AS ab_gap,
            (pm25_cf1_a+pm25_cf1_b)/2 AS ab_mean
            FROM PURPLEAIR_READING p JOIN DQ_RECORD r USING(record_id)""")
        cur.execute("""CREATE TEMP TABLE DQ_AIRNOW AS
            SELECT a.* FROM AIRNOW_OBS a JOIN DQ_RECORD r USING(record_id)
            WHERE a.latitude BETWEEN 41.3 AND 42.5
            AND a.longitude BETWEEN -88.5 AND -87.0
            AND UPPER(a.raw_record:COUNTRYCODE::VARCHAR)='US'""")
        queries = {
            "bronze_batches": "SELECT * FROM DQ_BATCHES ORDER BY batch",
            "bronze_sources": """SELECT source,record_type,COUNT(*) AS row_count,
                COUNT(DISTINCT record_id) AS unique_records,
                COUNT(DISTINCT snapshot_id) AS snapshots,
                MIN(retrieved_at_utc) AS first_retrieval,
                MAX(retrieved_at_utc) AS latest_retrieval,
                COUNT_IF(ARRAY_SIZE(payload:parse_errors::ARRAY)>0) AS flagged_rows
                FROM DQ_RECORD GROUP BY 1,2 ORDER BY 1,2""",
            "snapshots": """SELECT source,payload:time_basis::VARCHAR AS time_basis,
                COUNT(*) AS snapshots,
                COUNT_IF(NOT payload:parse_complete::BOOLEAN) AS incomplete
                FROM DQ_RECORD WHERE record_type='snapshot' GROUP BY 1,2""",
            "purpleair_cohorts": """SELECT cohort,COUNT(*) AS retrieved_rows,
                COUNT(DISTINCT sensor_id) AS sensors,
                COUNT(DISTINCT sensor_id,report_ts_utc) AS distinct_reports,
                COUNT_IF(sensor_id IS NULL OR report_ts_utc IS NULL) AS invalid_keys,
                MIN(report_ts_utc) AS first_report,MAX(report_ts_utc) AS latest_report,
                COUNT_IF(humidity_pct IS NULL) AS missing_humidity,
                COUNT_IF(humidity_pct NOT BETWEEN 0 AND 100) AS invalid_humidity,
                COUNT_IF(pm25_cf1_a IS NULL OR pm25_cf1_b IS NULL) AS missing_channels,
                COUNT_IF(pm25_cf1_a<0 OR pm25_cf1_b<0) AS negative_channels,
                COUNT_IF(report_age_seconds>180 OR report_age_seconds<0
                    OR report_age_seconds IS NULL) AS stale_or_invalid_clock,
                COUNT_IF(ab_gap>GREATEST(5,0.2*ab_mean)) AS project_ab_screen,
                APPROX_PERCENTILE(ab_gap,0.95) AS ab_gap_p95,
                APPROX_PERCENTILE(humidity_pct,0.05) AS humidity_p05,
                APPROX_PERCENTILE(humidity_pct,0.95) AS humidity_p95,
                MAX(ab_mean) AS max_raw_pm25,
                APPROX_PERCENTILE(report_age_seconds,0.95) AS report_age_p95
                FROM DQ_PA GROUP BY 1 ORDER BY 1""",
            "purpleair_duplicate_conflicts": """SELECT cohort,
                COUNT(*) AS repeated_keys,COUNT_IF(variants>1) AS conflicting_keys,
                SUM(n-1) AS duplicate_deliveries FROM (
                  SELECT cohort,sensor_id,report_ts_utc,COUNT(*) n,
                  COUNT(DISTINCT HASH(pm25_cf1_a,pm25_cf1_b,humidity_pct,
                    latitude,longitude,is_outdoor)) variants
                  FROM DQ_PA WHERE sensor_id IS NOT NULL AND report_ts_utc IS NOT NULL
                  GROUP BY 1,2,3 HAVING COUNT(*)>1) GROUP BY 1""",
            "purpleair_sensor_hours": """SELECT cohort,sensor_id,
                DATE_TRUNC('hour',report_ts_utc) AS hour_utc,
                COUNT(*) AS retrieved_rows,COUNT(DISTINCT report_ts_utc) AS reports,
                COUNT(DISTINCT FLOOR(DATE_PART('minute',report_ts_utc)/3)) AS bins,
                DATEDIFF('second',MIN(report_ts_utc),MAX(report_ts_utc))/60.0 AS span_minutes
                FROM DQ_PA WHERE report_ts_utc IS NOT NULL AND sensor_id IS NOT NULL
                GROUP BY 1,2,3 ORDER BY 1,2,3""",
            "purpleair_intervals": """SELECT cohort,COUNT(*) AS intervals,
                APPROX_PERCENTILE(seconds,0.5) AS seconds_p50,
                APPROX_PERCENTILE(seconds,0.95) AS seconds_p95,
                MAX(seconds) AS max_seconds FROM (
                  SELECT cohort,DATEDIFF('second',LAG(report_ts_utc) OVER
                    (PARTITION BY cohort,sensor_id ORDER BY report_ts_utc),
                    report_ts_utc) AS seconds
                  FROM (SELECT DISTINCT cohort,sensor_id,report_ts_utc FROM DQ_PA))
                WHERE seconds IS NOT NULL GROUP BY 1""",
            "airnow_chicago": """SELECT pollutant,COUNT(*) AS snapshot_slots,
                COUNT(DISTINCT airnow_site_id) AS sites,
                COUNT(DISTINCT airnow_site_id,observed_at_utc) AS site_hours,
                COUNT(DISTINCT observed_at_utc) AS observed_hours,
                MIN(observed_at_utc) AS first_hour,MAX(observed_at_utc) AS last_hour,
                COUNT_IF(concentration IS NULL) AS null_concentrations,
                COUNT_IF(concentration<0) AS negative_concentrations,
                COUNT_IF(concentration IS NULL AND aqi IS NOT NULL) AS aqi_only,
                COUNT_IF(concentration IS NULL AND aqi IS NULL) AS blank_slots
                FROM DQ_AIRNOW GROUP BY 1 ORDER BY 1""",
            "airnow_units": """SELECT pollutant,concentration_unit,COUNT(*) AS row_count
                FROM DQ_AIRNOW GROUP BY 1,2 ORDER BY 1,2""",
            "airnow_revision_keys": """SELECT pollutant,COUNT(*) AS logical_keys,
                COUNT_IF(variants>1) AS keys_with_changed_values,
                SUM(n-1) AS repeated_snapshot_slots FROM (
                  SELECT airnow_site_id,pollutant,observed_at_utc,COUNT(*) n,
                    COUNT(DISTINCT HASH(concentration,concentration_unit,aqi)) variants
                  FROM DQ_AIRNOW GROUP BY 1,2,3) GROUP BY 1 ORDER BY 1""",
            "airnow_duplicate_keys_within_snapshot": """SELECT COUNT(*) AS keys,
                COALESCE(SUM(n-1),0) AS extra_rows FROM (
                  SELECT snapshot_id,airnow_site_id,pollutant,COUNT(*) n
                  FROM DQ_AIRNOW GROUP BY 1,2,3 HAVING COUNT(*)>1)""",
        }
        for name, sql in queries.items():
            report[name] = rows(cur, sql)
            report["query_ids"][name] = cur.sfqid
            print(
                json.dumps({"query": name, "result_rows": len(report[name])}),
                flush=True,
            )
    config = {**settings(), "role": "AQ_LOADER"}
    with connect(config) as conn, conn.cursor() as cur:
        queries = {
            "epa_commits": "SELECT * FROM WAREHOUSE_COMMIT ORDER BY year",
            "epa_scope": """SELECT year,parameter_code,COUNT(*) AS row_count,
                COUNT(DISTINCT monitor_key) AS monitors,
                MIN(observed_at_utc) AS first_sample,MAX(observed_at_utc) AS last_sample,
                COUNT_IF(measurement_standard IS NULL) AS null_measurements,
                COUNT_IF(measurement_standard<0) AS negative_measurements,
                COUNT_IF(pm25_advisory_superseded) AS advisory_rows,
                COUNT_IF(NOT is_hour_aligned) AS nonaligned,
                COUNT_IF(site_sk='0') AS unknown_site,
                COUNT_IF(monitor_sk='0') AS unknown_monitor
                FROM FACT_EPA_HOURLY GROUP BY 1,2 ORDER BY 1,2""",
            "epa_chicago_months": "SELECT * FROM CHICAGO_PM25_MONTHLY ORDER BY 1,2,3",
            "epa_chicago_coverage": """SELECT year,parameter_code,monitor_key,
                units_of_measure,COUNT(*) AS row_count,
                MIN(observed_hour_utc) AS first_hour,MAX(observed_hour_utc) AS last_hour,
                DATEDIFF('hour',MIN(observed_hour_utc),MAX(observed_hour_utc))+1 AS span_hours,
                COUNT(DISTINCT observed_hour_utc) AS distinct_hours,
                COUNT_IF(pm25_advisory_superseded) AS advisory_rows,
                COUNT_IF(measurement_standard<0) AS negative_rows,
                MIN(latitude) AS latitude,MIN(longitude) AS longitude
                FROM CHICAGO_EPA_HOURLY WHERE parameter_code IN ('88101','88502')
                GROUP BY 1,2,3,4 ORDER BY 1,2,3,4""",
            "epa_duplicate_keys": """SELECT COUNT(*) AS duplicate_keys FROM (
                SELECT monitor_key,observed_hour_utc FROM FACT_EPA_HOURLY
                GROUP BY 1,2 HAVING COUNT(*)>1)""",
        }
        for name, sql in queries.items():
            report[name] = rows(cur, sql)
            report["query_ids"][name] = cur.sfqid
            print(
                json.dumps({"query": name, "result_rows": len(report[name])}),
                flush=True,
            )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=Path("output/quality/baseline.json")
    )
    args = parser.parse_args()
    report = profile()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, default=str) + "\n")
    print(json.dumps({"status": "profiled", "output": str(args.output)}))


if __name__ == "__main__":
    main()
