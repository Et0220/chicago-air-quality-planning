"""Load only committed live Parquet into Bronze, with atomic idempotent delivery."""

import argparse
import hashlib
import json
import os
import re
from pathlib import Path

import sqlparse

from spark.cloud_epa import save
from spark.live_contract import CONTRACT_VERSION, PREFIX
from warehouse.connection import connect, environment, settings
from warehouse.manifest import verify_snapshot, year_lock
from warehouse.sql import identifier, literal, render

ROOT = Path(__file__).resolve().parents[1]
BATCH_RE = r"aq-live-[0-9]{14}-[a-f0-9]{8}"


def validate_commit(commit, bucket):
    batch = commit["batch"]
    if (
        not re.fullmatch(BATCH_RE, batch)
        or commit["contract_version"] != CONTRACT_VERSION
    ):
        raise ValueError("Unexpected live batch or contract version")
    if commit["status"] != "verified" or commit["row_count"] <= 0:
        raise ValueError("Commit has no verified rows")
    root = f"gs://{bucket}/{PREFIX}/"
    files, seen = [], set()
    for item in commit["files"]:
        relative = item["uri"].removeprefix(root)
        if not re.fullmatch(
            r"batches/" + re.escape(batch) + r"/[A-Za-z0-9_.-]+\.parquet", relative
        ):
            raise ValueError("Parquet file escaped the committed live batch")
        if (
            item["uri"] in seen
            or not str(item["generation"]).isdigit()
            or item["bytes"] <= 0
            or not item["md5"]
        ):
            raise ValueError("Duplicate or invalid committed file")
        seen.add(item["uri"])
        files.append({**item, "relative_path": relative})
    counts = {}
    for row in commit["counts"]:
        key = (row["snapshot_id"], row["record_type"])
        if (
            not re.fullmatch(r"[a-f0-9]{64}", key[0])
            or key[1] not in {"snapshot", "observation", "exception"}
            or key in counts
            or row["rows"] <= 0
        ):
            raise ValueError("Invalid snapshot counts")
        counts[key] = row["rows"]
    snapshots = {s for (s, kind), n in counts.items() if kind == "snapshot" and n == 1}
    if (
        not files
        or sum(counts.values()) != commit["row_count"]
        or snapshots != set(commit["snapshot_ids"])
        or len(snapshots) != len(commit["snapshot_ids"])
        or {s for s, _ in counts} != snapshots
        or len(commit["snapshot_ids"]) != commit["snapshot_count"]
    ):
        raise ValueError("Commit does not reconcile")
    return files, counts


def read_commit(client, bucket, batch):
    if not re.fullmatch(BATCH_RE, batch):
        raise ValueError("Invalid live batch ID")
    blob = client.bucket(bucket).blob(f"{PREFIX}/_commits/{batch}.json")
    blob.reload()
    raw = blob.download_as_bytes(if_generation_match=int(blob.generation))
    commit = json.loads(raw)
    if commit["batch"] != batch:
        raise ValueError("Commit identity mismatch")
    files, counts = validate_commit(commit, bucket)
    return {
        "commit": commit,
        "files": files,
        "expected": counts,
        "commit_uri": f"gs://{bucket}/{blob.name}",
        "commit_generation": str(blob.generation),
        "commit_sha256": hashlib.sha256(raw).hexdigest(),
    }


def copy_statements(files):
    for offset in range(0, len(files), 1000):
        names = ", ".join(
            literal(r["relative_path"]) for r in files[offset : offset + 1000]
        )
        yield (
            "COPY INTO LIVE_RAW (payload, filename) FROM "
            "(SELECT $1, METADATA$FILENAME FROM @LIVE_BRONZE_STAGE) "
            f"FILES=({names}) FILE_FORMAT=(TYPE=PARQUET USE_LOGICAL_TYPE=TRUE) "
            "ON_ERROR=ABORT_STATEMENT FORCE=TRUE PURGE=FALSE"
        )


def schema_config():
    config = settings()
    config["query_tag"] = "air-quality:S14:bronze"
    config["role"] = "AQ_LIVE_LOADER"
    config["schema"] = identifier(
        os.getenv("AIR_QUALITY_SNOWFLAKE_BRONZE_SCHEMA", "BRONZE")
    )
    return config


def prepare(config, snapshot=None):
    folder = (
        ROOT / "output/live" / (snapshot["commit"]["batch"] if snapshot else "schema")
    )
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("004_live_bronze.sql",):
        (folder / name).write_text(render(ROOT / "snowflake/ddl" / name, config))
    if snapshot:
        (folder / "copy_live.sql").write_text(
            ";\n".join(copy_statements(snapshot["files"])) + ";\n"
        )
    return folder


def bootstrap(config):
    folder = prepare(config)
    with connect(config, bootstrap=True) as conn, conn.cursor() as cur:
        for name in ("004_live_bronze.sql",):
            for statement in sqlparse.split((folder / name).read_text()):
                cur.execute(statement)
        rows = cur.execute("DESC STORAGE INTEGRATION AQ_LIVE_GCS_READ").fetchall()
    return {
        "status": "schema_created",
        "storage_gcp_service_account": next(
            r[2] for r in rows if r[0] == "STORAGE_GCP_SERVICE_ACCOUNT"
        ),
    }


def check_counts(cur, snapshot, table):
    ids = ",".join(literal(s) for s in snapshot["commit"]["snapshot_ids"])
    rows = cur.execute(
        f"SELECT snapshot_id,record_type,COUNT(*) FROM {table} "
        f"WHERE snapshot_id IN ({ids}) GROUP BY 1,2"
    ).fetchall()
    actual = {(s, kind): int(n) for s, kind, n in rows}
    if actual != snapshot["expected"]:
        raise ValueError("Bronze snapshot row counts do not reconcile")


def stage(cur, config, snapshot):
    props = cur.execute("DESC STAGE LIVE_BRONZE_STAGE").fetchall()
    urls = [r[3] for r in props if r[1] == "URL"]
    if len(urls) != 1 or json.loads(urls[0]) != [f"gcs://{config['bucket']}/{PREFIX}/"]:
        raise ValueError("Live external stage points to the wrong prefix")
    cur.execute(
        "CREATE OR REPLACE TEMP TABLE LIVE_RAW (payload VARIANT, filename VARCHAR)"
    )
    cur.execute(
        "CREATE OR REPLACE TEMP TABLE LIVE_FILES "
        "(relative_path VARCHAR, uri VARCHAR, generation VARCHAR)"
    )
    cur.executemany(
        "INSERT INTO LIVE_FILES VALUES (%s,%s,%s)",
        [(r["relative_path"], r["uri"], r["generation"]) for r in snapshot["files"]],
    )
    results = []
    for statement in copy_statements(snapshot["files"]):
        rows = cur.execute(statement).fetchall()
        columns = [d[0].lower() for d in cur.description]
        results.extend(dict(zip(columns, row)) for row in rows)
    if len(results) != len(snapshot["files"]) or any(
        r["status"] != "LOADED" or int(r["errors_seen"]) for r in results
    ):
        raise ValueError("COPY did not load every exact file without errors")
    cur.execute("""CREATE OR REPLACE TEMP TABLE LIVE_TYPED AS SELECT
        r.payload:record_id::VARCHAR AS record_id,
        r.payload:snapshot_id::VARCHAR AS snapshot_id,
        r.payload:source::VARCHAR AS source,
        r.payload:record_type::VARCHAR AS record_type,
        r.payload:source_uri::VARCHAR AS source_uri,
        r.payload:source_generation::VARCHAR AS source_generation,
        r.payload:source_row_number::NUMBER AS source_row_number,
        r.payload:retrieved_at_utc::TIMESTAMP_NTZ(6) AS retrieved_at_utc,
        r.payload AS payload, r.payload:record_hash::VARCHAR AS payload_hash,
        f.uri AS parquet_uri, f.generation AS parquet_generation
        FROM LIVE_RAW r JOIN LIVE_FILES f ON ENDSWITH(r.filename,f.relative_path)""")
    raw_count = cur.execute("SELECT COUNT(*) FROM LIVE_RAW").fetchone()[0]
    count, unique, bad = cur.execute(
        """SELECT COUNT(*),COUNT(DISTINCT record_id),
        COUNT_IF(record_id IS NULL OR snapshot_id IS NULL OR source_uri IS NULL
        OR source_generation IS NULL OR source_row_number IS NULL
        OR retrieved_at_utc IS NULL OR source NOT IN ('purpleair','airnow')
        OR payload_hash IS NULL OR LENGTH(payload_hash) <> 64
        OR source IS NULL OR record_type IS NULL
        OR payload:contract_version IS NULL
        OR payload:contract_version::VARCHAR <> %s)
        FROM LIVE_TYPED""",
        (CONTRACT_VERSION,),
    ).fetchone()
    if (
        raw_count != snapshot["commit"]["row_count"]
        or count != raw_count
        or unique != count
        or bad
    ):
        raise ValueError("Missing, duplicate, invalid, or uncommitted Bronze rows")
    check_counts(cur, snapshot, "LIVE_TYPED")


def promote(cur, snapshot):
    conflicts = cur.execute("""SELECT COUNT(*) FROM LIVE_TYPED s JOIN LIVE_RECORD t
        ON s.record_id=t.record_id WHERE s.payload_hash<>t.payload_hash""").fetchone()[
        0
    ]
    if conflicts:
        raise ValueError("Existing Bronze identity has different contents")
    cur.execute(
        """MERGE INTO LIVE_RECORD t USING LIVE_TYPED s ON t.record_id=s.record_id
        WHEN NOT MATCHED THEN INSERT
        (record_id,snapshot_id,source,record_type,source_uri,source_generation,
         source_row_number,retrieved_at_utc,payload,payload_hash,
         parquet_uri,parquet_generation,first_load_batch)
        VALUES (s.record_id,s.snapshot_id,s.source,s.record_type,s.source_uri,
         s.source_generation,s.source_row_number,s.retrieved_at_utc,s.payload,
         s.payload_hash,s.parquet_uri,s.parquet_generation,%s)""",
        (snapshot["commit"]["batch"],),
    )
    check_counts(cur, snapshot, "LIVE_RECORD")
    cur.execute(
        """INSERT INTO LIVE_LOAD_BATCH
        (batch,commit_sha256,commit_generation,row_count) VALUES (%s,%s,%s,%s)""",
        (
            snapshot["commit"]["batch"],
            snapshot["commit_sha256"],
            snapshot["commit_generation"],
            snapshot["commit"]["row_count"],
        ),
    )


def load(client, config, batch):
    snapshot = read_commit(client, config["bucket"], batch)
    folder = prepare(config, snapshot)
    with year_lock(client, config["bucket"], PREFIX, "snowflake-bronze"):
        verify_snapshot(client, snapshot)
        with connect(config) as conn, conn.cursor() as cur:
            prior = cur.execute(
                "SELECT commit_sha256,commit_generation,row_count "
                "FROM LIVE_LOAD_BATCH WHERE batch=%s",
                (batch,),
            ).fetchall()
            if prior:
                expected = (
                    snapshot["commit_sha256"],
                    snapshot["commit_generation"],
                    snapshot["commit"]["row_count"],
                )
                if len(prior) != 1 or tuple(prior[0]) != expected:
                    raise ValueError("Loaded commit ledger changed")
                check_counts(cur, snapshot, "LIVE_RECORD")
                return {"status": "unchanged", "batch": batch}
            stage(cur, config, snapshot)  # DDL must precede BEGIN.
            cur.execute("BEGIN")
            try:
                promote(cur, snapshot)
                verify_snapshot(client, snapshot)
                cur.execute("COMMIT")
            except BaseException:
                cur.execute("ROLLBACK")
                raise
    result = {
        "status": "loaded",
        "batch": batch,
        "rows": snapshot["commit"]["row_count"],
    }
    save(folder / "load_result.json", result)
    return result


def main():
    environment()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "bootstrap", "load", "sync"])
    parser.add_argument("--batch")
    args = parser.parse_args()
    config = schema_config()
    if args.action == "bootstrap":
        result = bootstrap(config)
    elif args.action == "prepare" and not args.batch:
        result = {"status": "prepared", "folder": str(prepare(config))}
    else:
        from google.cloud import storage

        with storage.Client(project=config["project"]) as client:
            if args.action == "sync":
                batches = sorted(
                    b.name.rsplit("/", 1)[1].removesuffix(".json")
                    for b in client.list_blobs(
                        config["bucket"], prefix=f"{PREFIX}/_commits/"
                    )
                    if b.name.endswith(".json")
                )
                result = {"batches": [load(client, config, batch) for batch in batches]}
            elif not args.batch:
                parser.error("--batch is required for load")
            elif args.action == "prepare":
                snapshot = read_commit(client, config["bucket"], args.batch)
                verify_snapshot(client, snapshot)
                result = {
                    "status": "prepared",
                    "folder": str(prepare(config, snapshot)),
                }
            else:
                result = load(client, config, args.batch)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
