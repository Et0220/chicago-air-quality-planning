# SQL expressions retain their logical grouping across generated statements.
# ruff: noqa: E501
"""Exercise the real Silver SQL in an isolated, disposable Snowflake schema."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import sqlparse

from spark.cloud_epa import save
from warehouse import silver, silver_sql
from warehouse.connection import connect, environment
from warehouse.sql import ROOT

PENDING_ROWS = []


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def insert_snapshot(
    cur, batch, label, source, retrieved, observations, hour=None, complete=True
):
    sid = digest(label)
    common = {
        "time_basis": "collector_retrieval",
        "receipt_uri": f"gs://fixture/receipt/{label}" if source == "airnow" else None,
        "snapshot_hour_utc": hour,
    }
    payloads = [
        ("observation", i, {**common, **payload})
        for i, payload in enumerate(observations, 1)
    ]
    payloads.append(
        (
            "snapshot",
            0,
            {
                **common,
                "raw_row_count": len(observations),
                "observation_count": len(observations),
                "exception_count": 0,
                "parse_complete": complete,
            },
        )
    )
    for kind, ordinal, payload in payloads:
        payload.setdefault("parse_errors", [])
        payload.setdefault("raw_record_json", "{}")
        record = digest(f"{label}/{kind}/{ordinal}")
        PENDING_ROWS.append(
            (
                record,
                sid,
                source,
                kind,
                f"gs://fixture/{label}",
                ordinal,
                retrieved,
                json.dumps(payload),
                digest(json.dumps(payload)),
                batch,
            ),
        )


def commit_batch(cur, batch):
    assert all(row[-1] == batch for row in PENDING_ROWS)
    cur.execute(
        """INSERT INTO LIVE_RECORD(record_id,snapshot_id,source,record_type,
        source_uri,source_generation,source_row_number,retrieved_at_utc,payload,
        payload_hash,parquet_uri,parquet_generation,first_load_batch)
        SELECT value[0]::VARCHAR,value[1]::VARCHAR,value[2]::VARCHAR,value[3]::VARCHAR,
        value[4]::VARCHAR,'1',value[5]::NUMBER,value[6]::VARCHAR::TIMESTAMP_NTZ,
        PARSE_JSON(value[7]::VARCHAR),value[8]::VARCHAR,'gs://fixture/data','1',
        value[9]::VARCHAR FROM TABLE(FLATTEN(input=>PARSE_JSON(%s)))""",
        (json.dumps(PENDING_ROWS),),
    )
    PENDING_ROWS.clear()
    cur.execute(
        """INSERT INTO LIVE_LOAD_BATCH(batch,commit_sha256,commit_generation,row_count)
        SELECT %s,%s,'1',COUNT(*) FROM LIVE_RECORD WHERE first_load_batch=%s""",
        (batch, digest(batch), batch),
    )


def air(site, value):
    return {
        "airnow_site_id": site,
        "pollutant": "PM25",
        "observed_at_utc": "2026-12-04T19:00:00Z",
        "latitude": 41.9,
        "longitude": -87.6,
        "concentration": value,
        "concentration_unit": "UG/M3",
        "aqi": None,
        "raw_record_json": json.dumps({"COUNTRYCODE": "US", "SITENAME": site}),
    }


def run():
    PENDING_ROWS.clear()
    environment()
    strategy, _ = silver.policy()
    schema = "_SILVER_TEST_" + uuid4().hex[:12].upper()
    cfg = {**silver.config(), "schema": schema, "bronze_schema": schema}
    qualified = f"{cfg['database']}.{schema}"
    as_of = "2026-12-04T22:00:00+00:00"
    results = {"schema": qualified, "checks": {}}
    with connect(cfg, bootstrap=True) as conn, conn.cursor() as cur:
        cur.execute(f"USE WAREHOUSE {cfg['warehouse']}")
        cur.execute(f"CREATE SCHEMA {qualified}")
        cur.execute(f"USE SCHEMA {qualified}")
        try:
            for statement in sqlparse.split(
                (ROOT / "snowflake/ddl/004_live_bronze.sql").read_text()
            ):
                clean = sqlparse.format(statement, strip_comments=True).strip()
                if clean.startswith(
                    "CREATE TABLE IF NOT EXISTS LIVE_"
                ) or clean.startswith("CREATE OR REPLACE VIEW"):
                    cur.execute(clean)
            for statement in silver_sql.table_ddl(qualified):
                cur.execute(statement)
            cur.execute("""CREATE TABLE PROCESSED_BATCH(batch VARCHAR,commit_sha256 VARCHAR,
                commit_generation VARCHAR,bronze_row_count NUMBER,method_version VARCHAR,processed_at_utc TIMESTAMP_NTZ)""")
            start = datetime(2026, 12, 4, 21, tzinfo=UTC)
            for sensor, count in [
                (164317, 20),
                (175417, 16),
                (287190, 20),
                (192837, 20),
                (185079, 20),
                (101643, 20),
                (175455, 20),
            ]:
                for i in range(count):
                    when = start + timedelta(minutes=3 * i, seconds=10)
                    payload = {
                        "sensor_id": sensor,
                        "report_ts_utc": when.isoformat(),
                        "response_ts_utc": (when + timedelta(seconds=30)).isoformat(),
                        "latitude": 41.9,
                        "longitude": -87.6,
                        "is_outdoor": True,
                        "pm25_cf1_a": 10.0,
                        "pm25_cf1_b": 12.0,
                        "humidity_pct": 50.0,
                    }
                    if sensor == 164317:
                        payload.update(
                            pm25_cf1_a=10.1 + 0.1 * (i % 3),
                            pm25_cf1_b=12.1 + 0.1 * (i % 3),
                        )
                    if sensor == 101643:
                        payload["report_ts_utc"] = (
                            start + timedelta(minutes=(i * 3 // 2) * 2, seconds=10)
                        ).isoformat()
                    if sensor == 175455:
                        if i == 0:
                            payload["humidity_pct"] = 101
                        if i == 1:
                            payload["pm25_cf1_a"] = None
                        if i == 2:
                            payload["pm25_cf1_a"] = -1
                        if i == 3:
                            payload["response_ts_utc"] = (
                                when - timedelta(seconds=1)
                            ).isoformat()
                    if sensor == 185079:
                        payload.update(pm25_cf1_a=0, pm25_cf1_b=0, humidity_pct=100)
                    if sensor == 192837:
                        if i == 0:
                            payload["humidity_pct"] = None
                        if i == 1:
                            payload["is_outdoor"] = False
                        if i == 2:
                            payload["response_ts_utc"] = (
                                when + timedelta(seconds=181)
                            ).isoformat()
                        if i == 3:
                            payload["pm25_cf1_b"] = 100
                    insert_snapshot(
                        cur,
                        "one",
                        f"pa-{sensor}-{i}",
                        "purpleair",
                        (when + timedelta(seconds=200)).isoformat(),
                        [payload],
                    )
                    if sensor == 164317:
                        insert_snapshot(
                            cur,
                            "one",
                            f"pa-copy-{i}",
                            "purpleair",
                            (when + timedelta(seconds=210)).isoformat(),
                            [payload],
                        )
                    if sensor == 287190 and i == 0:
                        insert_snapshot(
                            cur,
                            "one",
                            "pa-conflict",
                            "purpleair",
                            (when + timedelta(seconds=220)).isoformat(),
                            [{**payload, "humidity_pct": 60}],
                        )
            hour = "2026-12-04T19:00:00Z"
            a = [air("170310001", 10), air("170310002", 20), air("170310003", 30)]
            insert_snapshot(
                cur, "one", "air-A", "airnow", "2026-12-04T20:00:00Z", a, hour
            )
            commit_batch(cur, "one")
            first = silver.refresh_connection(conn, cfg, strategy, "fixture-v1", as_of)
            assert first["new_batches"] == 1
            cur.execute(
                "SELECT sensor_id,valid_report_count,valid_bins,is_eligible,pm25_corrected FROM PA_HOURLY WHERE observed_hour_utc='2026-12-04 21:00:00'"
            )
            hours = {r[0]: r[1:] for r in cur.fetchall()}
            assert hours[164317][:3] == (20, 20, True), hours
            assert abs(hours[164317][3] - 7.30618) < 1e-9
            assert hours[175417][:3] == (16, 16, False)
            assert hours[287190][:3] == (19, 19, True)
            assert hours[192837][:3] == (16, 16, False)
            assert hours[185079][2] and hours[185079][3] < 0
            assert hours[101643][:3] == (20, 20, True)
            assert hours[175455][:3] == (16, 16, False)
            assert (
                cur.execute(
                    "SELECT retrieval_count FROM PA_REPORT WHERE sensor_id=164317 LIMIT 1"
                ).fetchone()[0]
                == 2
            )
            assert (
                cur.execute(
                    "SELECT COUNT(*) FROM PA_HOURLY WHERE sensor_id=310731 AND observed_hour_utc='2026-12-04 21:00:00' AND report_count=0 AND NOT is_eligible"
                ).fetchone()[0]
                == 1
            )
            results["checks"][
                "pa_dedup_completeness_conflicts_missingness_negative_correction"
            ] = "passed"
            results["checks"]["native_two_minute_update_aliasing"] = "passed"
            b = [air("170310001", 15), air("170310002", None)]
            insert_snapshot(
                cur, "two", "air-B", "airnow", "2026-12-04T20:10:00Z", b, hour
            )
            commit_batch(cur, "two")
            silver.refresh_connection(conn, cfg, strategy, "fixture-v1", as_of)
            cur.execute(
                "SELECT airnow_site_id,concentration_raw,observation_status FROM AIRNOW_HOURLY ORDER BY 1"
            )
            assert cur.fetchall() == [
                ("170310001", 15.0, "present"),
                ("170310002", None, "withdrawn_value"),
                ("170310003", None, "site_absent"),
            ]
            results["checks"]["airnow_null_and_missing_site_withdrawals"] = "passed"
            insert_snapshot(
                cur, "three", "air-A-again", "airnow", "2026-12-04T20:20:00Z", a, hour
            )
            insert_snapshot(
                cur,
                "three",
                "air-late-B",
                "airnow",
                "2026-12-04T20:15:00Z",
                [air("170310001", 99)],
                hour,
            )
            insert_snapshot(
                cur,
                "three",
                "air-incomplete",
                "airnow",
                "2026-12-04T20:30:00Z",
                [air("170310001", 999)],
                hour,
                False,
            )
            insert_snapshot(
                cur, "three", "air-empty", "airnow", "2026-12-04T20:40:00Z", [], hour
            )
            commit_batch(cur, "three")
            silver.refresh_connection(conn, cfg, strategy, "fixture-v1", as_of)
            assert (
                cur.execute(
                    "SELECT concentration_raw FROM AIRNOW_HOURLY WHERE airnow_site_id='170310001'"
                ).fetchone()[0]
                == 10
            )
            assert cur.execute(
                "SELECT excluded_snapshots,newer_excluded_snapshot FROM AIRNOW_HOUR_STATUS"
            ).fetchone() == (2, True)
            results["checks"]["airnow_reversion_late_arrival_incomplete_empty"] = (
                "passed"
            )
            replay = silver.refresh_connection(conn, cfg, strategy, "fixture-v1", as_of)
            assert replay["status"] == "unchanged", replay
            results["checks"]["replay"] = "unchanged"
            results["checks"]["fractional_hourly_aggregation"] = "passed"
            insert_snapshot(
                cur,
                "four",
                "air-duplicates",
                "airnow",
                "2026-12-04T20:45:00Z",
                [air("170310001", 5), air("170310001", 100), air("170310002", 7)],
                hour,
            )
            commit_batch(cur, "four")
            silver.refresh_connection(conn, cfg, strategy, "fixture-v1", as_of)
            assert cur.execute(
                "SELECT snapshot_key_rows,concentration_usable FROM AIRNOW_HOURLY WHERE airnow_site_id='170310001'"
            ).fetchone() == (2, False)
            results["checks"]["ambiguous_source_key"] = "flagged_not_accepted"
            before = cur.execute(
                "SELECT airnow_site_id,row_hash FROM AIRNOW_HOURLY ORDER BY 1"
            ).fetchall()
            insert_snapshot(
                cur,
                "five",
                "air-after-rollback",
                "airnow",
                "2026-12-04T20:50:00Z",
                [air("170310001", 500)],
                hour,
            )
            commit_batch(cur, "five")

            def fail(name):
                if name == "AIRNOW_HOURLY":
                    raise RuntimeError("injected_rollback_check")

            try:
                silver.refresh_connection(
                    conn, cfg, strategy, "fixture-v1", as_of, after_merge=fail
                )
                raise AssertionError("Expected injected rollback")
            except RuntimeError as exc:
                assert str(exc) == "injected_rollback_check"
            assert (
                cur.execute(
                    "SELECT airnow_site_id,row_hash FROM AIRNOW_HOURLY ORDER BY 1"
                ).fetchall()
                == before
            )
            assert (
                cur.execute(
                    "SELECT COUNT(*) FROM PROCESSED_BATCH WHERE batch='five'"
                ).fetchone()[0]
                == 0
            )
            results["checks"]["atomic_rollback"] = "passed"
            cur.execute("""SELECT CONVERT_TIMEZONE('UTC','America/Chicago',column1::TIMESTAMP_NTZ) FROM VALUES
                ('2026-11-01 06:00:00'),('2026-11-01 07:00:00')""")
            local = cur.fetchall()
            assert local[0] == local[1]
            results["checks"]["dst_utc_keys"] = "passed"
            values = [0, 10, 569.9, 570, 600, 611, 1000]
            for value in values:
                got = cur.execute(
                    "SELECT " + silver_sql.correction_sql(str(value), "50")
                ).fetchone()[0]
                linear = 0.524 * value - 0.0862 * 50 + 5.75
                quadratic = 0.000421 * value * value + 0.392 * value + 3.44
                expected = (
                    linear
                    if value < 570
                    else (0.0244 * value - 13.9) * quadratic
                    + (1 - (0.0244 * value - 13.9)) * linear
                    if value < 611
                    else quadratic
                )
                assert abs(float(got) - expected) < 1e-8, (value, got, expected)
            results["checks"]["published_cf1_correction_branches"] = "passed"
            results["status"] = "passed"
        finally:
            cur.execute(f"DROP SCHEMA {qualified}")
    save(ROOT / "output/silver/history_check.json", results)
    print(json.dumps(results))
    return results


if __name__ == "__main__":
    run()
