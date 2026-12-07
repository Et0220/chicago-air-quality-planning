# SQL expressions retain their logical grouping across generated statements.
# ruff: noqa: E501
"""Incremental, transactional Silver refresh from immutable Bronze load ledgers."""

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import yaml

from spark.cloud_epa import save
from spark.live_contract import PREFIX
from warehouse import silver_sql as sql
from warehouse.connection import connect, environment, settings
from warehouse.manifest import year_lock
from warehouse.sql import identifier, literal

ROOT = Path(__file__).resolve().parents[1]


def config():
    return {
        **settings(),
        "schema": "SILVER",
        "role": "AQ_LIVE_LOADER",
        "bronze_schema": "BRONZE",
        "query_tag": "air-quality:S16:silver",
    }


def names(cfg):
    db = identifier(cfg["database"])
    return (
        f"{db}.{identifier(cfg['bronze_schema'])}",
        f"{db}.{identifier(cfg['schema'])}",
    )


def policy():
    raw = (ROOT / "config/collection_strategy.yaml").read_bytes()
    strategy = yaml.safe_load(raw)
    pa, qc = strategy["purpleair"], strategy["quality"]
    start = datetime.fromisoformat(pa["planned_first_poll_utc"])
    end = datetime.fromisoformat(pa["stop_after_utc"])
    if not (
        start.tzinfo and end.tzinfo and 0 < (end - start).total_seconds() <= 999 * 3600
    ):
        raise ValueError("The hourly cohort grid requires a bounded UTC campaign")
    if start.minute or start.second or end.minute or end.second:
        raise ValueError("Campaign boundaries must be whole UTC hours")
    if (
        pa["interval_seconds"] != 180
        or qc["expected_samples_per_hour"] != 20
        or qc["sample_bin_minutes"] != 3
        or qc.get("sample_bin_basis") != "response_timestamp_of_unique_report"
    ):
        raise ValueError("Silver v1 is for the reviewed three-minute campaign")
    digest = hashlib.sha256(
        raw + Path(__file__).read_bytes() + Path(sql.__file__).read_bytes()
    ).hexdigest()
    return strategy, "silver-v1-" + digest[:16]


def bootstrap(cfg):
    bronze, silver = names(cfg)
    statements = [f"CREATE SCHEMA IF NOT EXISTS {silver}"] + sql.table_ddl(silver)
    statements += [
        f"""CREATE TABLE IF NOT EXISTS {silver}.PROCESSED_BATCH (
        batch VARCHAR NOT NULL,commit_sha256 VARCHAR NOT NULL,commit_generation VARCHAR NOT NULL,
        bronze_row_count NUMBER NOT NULL,method_version VARCHAR NOT NULL,processed_at_utc TIMESTAMP_NTZ(6),PRIMARY KEY(batch))""",
        f"GRANT USAGE,CREATE TABLE,CREATE VIEW ON SCHEMA {silver} TO ROLE AQ_LIVE_LOADER",
        f"GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA {silver} TO ROLE AQ_LIVE_LOADER",
        f"GRANT USAGE ON SCHEMA {silver} TO ROLE AQ_LOADER",
        f"GRANT SELECT ON ALL TABLES IN SCHEMA {silver} TO ROLE AQ_LOADER",
        f"""CREATE OR REPLACE VIEW {silver}.PA_HOURLY_ACCEPTED AS
            SELECT *,CONVERT_TIMEZONE('UTC','America/Chicago',observed_hour_utc) AS chicago_hour,
              DATEDIFF('minute',observed_hour_utc,CONVERT_TIMEZONE('UTC','America/Chicago',observed_hour_utc)) AS chicago_utc_offset_minutes,
              GREATEST(pm25_corrected,0) AS pm25_corrected_display
            FROM {silver}.PA_HOURLY WHERE is_eligible""",
        f"""CREATE OR REPLACE VIEW {silver}.AIRNOW_CHICAGO_HOURLY AS
            SELECT *,CONVERT_TIMEZONE('UTC','America/Chicago',observed_hour_utc) AS chicago_hour
            FROM {silver}.AIRNOW_HOURLY WHERE is_in_study_area""",
        f"""CREATE OR REPLACE VIEW {silver}.EPA_CHICAGO_ANALYSIS AS
            SELECT *,site_sk='0' OR monitor_sk='0' AS dimension_history_unknown
            FROM {identifier(cfg["database"])}.ANALYTICS.CHICAGO_EPA_HOURLY""",
        f"""CREATE OR REPLACE VIEW {silver}.PA_RECORD_REJECTIONS AS
            SELECT r.record_id,r.snapshot_id,r.source_uri,r.source_generation,r.payload:parse_errors AS parse_errors
            FROM {bronze}.LIVE_RECORD r WHERE source='purpleair' AND record_type='observation'
            AND (payload:sensor_id IS NULL OR payload:report_ts_utc IS NULL)""",
        f"GRANT SELECT ON ALL VIEWS IN SCHEMA {silver} TO ROLE AQ_LIVE_LOADER",
        f"GRANT SELECT ON ALL VIEWS IN SCHEMA {silver} TO ROLE AQ_LOADER",
    ]
    save(ROOT / "output/silver/schema_plan.json", {"statements": statements})
    with connect(cfg, bootstrap=True) as conn, conn.cursor() as cur:
        for statement in statements:
            cur.execute(statement)
    return {"status": "created", "schema": silver}


def scalar(cur, statement):
    return cur.execute(statement).fetchone()[0]


def refresh_connection(conn, cfg, strategy, version, as_of, after_merge=None):
    """Stage before BEGIN; the ledger and all four tables commit together."""
    bronze, silver = names(cfg)
    report = {"as_of_utc": as_of, "method_version": version, "stages": {}, "merges": {}}
    with conn.cursor() as cur:
        mismatches = scalar(
            cur,
            f"""SELECT COUNT(*) FROM {silver}.PROCESSED_BATCH p JOIN {bronze}.LIVE_LOAD_BATCH b USING(batch)
            WHERE p.commit_sha256<>b.commit_sha256 OR p.commit_generation<>b.commit_generation OR p.bronze_row_count<>b.row_count""",
        )
        if mismatches:
            raise ValueError("Previously processed immutable Bronze commit changed")
        for label, statement in sql.preparations(
            bronze, silver, strategy, version, as_of
        ):
            cur.execute(statement)
            report["stages"][label] = cur.sfqid
            print(json.dumps({"event": "silver_stage", "stage": label}), flush=True)
        report["new_batches"] = scalar(cur, "SELECT COUNT(*) FROM NEW_BATCH")
        report["new_bronze_rows"] = scalar(
            cur, "SELECT COALESCE(SUM(row_count),0) FROM NEW_BATCH"
        )
        for name, keys in sql.KEYS.items():
            invalid = scalar(
                cur,
                f"SELECT COUNT(*) FROM STAGE_{name} WHERE "
                + " OR ".join(f"{k} IS NULL" for k in keys),
            )
            duplicates = scalar(
                cur,
                f"SELECT COUNT(*) FROM (SELECT {','.join(keys)} FROM STAGE_{name} GROUP BY {','.join(keys)} HAVING COUNT(*)>1)",
            )
            if invalid or duplicates:
                raise ValueError(f"Invalid or duplicate keys in {name}")
        if scalar(
            cur,
            """SELECT COUNT(*) FROM STAGE_PA_HOURLY WHERE is_eligible AND
            (valid_report_count<17 OR valid_bins<17 OR sample_span_minutes<35 OR NOT window_closed
            OR cohort<>'campaign_3min' OR pm25_corrected IS NULL)""",
        ):
            raise ValueError("An incomplete hour was accepted")
        if scalar(
            cur,
            """SELECT COUNT(*) FROM STAGE_AIRNOW_HOURLY WHERE
            is_withdrawn AND (concentration_raw IS NOT NULL OR aqi IS NOT NULL)""",
        ):
            raise ValueError("A withdrawal resurrected an earlier value")
        cur.execute("BEGIN")
        try:
            for name in sql.TABLES:
                cur.execute(sql.merge(silver, name))
                report["merges"][name] = list(cur.fetchone())
                if after_merge:
                    after_merge(name)
            cur.execute(f"""MERGE INTO {silver}.PROCESSED_BATCH t USING NEW_BATCH s ON t.batch=s.batch
                WHEN MATCHED THEN UPDATE SET method_version={literal(version)},processed_at_utc={literal(as_of)}::TIMESTAMP_NTZ
                WHEN NOT MATCHED THEN INSERT(batch,commit_sha256,commit_generation,bronze_row_count,method_version,processed_at_utc)
                VALUES(s.batch,s.commit_sha256,s.commit_generation,s.row_count,{literal(version)},{literal(as_of)}::TIMESTAMP_NTZ)""")
            if after_merge:
                after_merge("PROCESSED_BATCH")
            cur.execute("COMMIT")
        except BaseException:
            cur.execute("ROLLBACK")
            raise
        report["counts"] = {
            name: scalar(cur, f"SELECT COUNT(*) FROM {silver}.{name}")
            for name in sql.TABLES
        }
        report["accepted_campaign_hours"] = scalar(
            cur, f"SELECT COUNT(*) FROM {silver}.PA_HOURLY WHERE is_eligible"
        )
        report["ledger_batches"] = scalar(
            cur, f"SELECT COUNT(*) FROM {silver}.PROCESSED_BATCH"
        )
        changed = report["new_batches"] or any(
            any(n for n in result) for result in report["merges"].values()
        )
        report["status"] = "refreshed" if changed else "unchanged"
    return report


def refresh(client, cfg=None, as_of=None):
    cfg = cfg or config()
    strategy, version = policy()
    as_of = as_of or datetime.now(UTC).isoformat()
    with year_lock(client, cfg["bucket"], PREFIX, "snowflake-silver"):
        with connect(cfg) as conn:
            report = refresh_connection(conn, cfg, strategy, version, as_of)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    save(ROOT / f"output/silver/runs/{stamp}.json", report)
    client.bucket(cfg["bucket"]).blob(
        f"{PREFIX}/_silver/{stamp}.json"
    ).upload_from_string(json.dumps(report), content_type="application/json")
    return report


def main():
    environment()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["bootstrap", "refresh"])
    parser.add_argument("--as-of")
    args = parser.parse_args()
    if args.as_of:
        instant = datetime.fromisoformat(args.as_of.replace("Z", "+00:00"))
        if instant.tzinfo is None or instant > datetime.now(UTC):
            parser.error("Use an aware, nonfuture verification cutoff")
        args.as_of = instant.astimezone(UTC).isoformat()
    if args.action == "bootstrap":
        result = bootstrap(config())
    else:
        from google.cloud import storage

        with storage.Client(project=config()["project"]) as client:
            result = refresh(client, as_of=args.as_of)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
