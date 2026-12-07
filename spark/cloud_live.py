"""S14: discover immutable raw events, submit Dataproc, publish exact Parquet files.

Discovery uses object identities rather than observation-time watermarks, so a
new revision of an old hour is still eligible. A global publication lock avoids
overlapping snapshots; immutable commits are the incremental progress ledger.
"""

import argparse
import base64
import hashlib
import json
import os
import re
import zipfile
from datetime import UTC, datetime, timedelta
from itertools import zip_longest
from pathlib import Path
from uuid import uuid4

import yaml

from spark.cloud_epa import blob_for, copy_verified, save
from spark.dataproc_api import BatchNotFound, batch_body, request
from spark.live_contract import CONTRACT_VERSION, PREFIX, digest, snapshot_id
from warehouse.connection import environment, settings

ROOT = Path(__file__).resolve().parents[1]
CODE_FILES = (
    "spark/__init__.py",
    "spark/live_contract.py",
    "spark/normalize_live.py",
    "spark/run_live.py",
    "spark/io.py",
)


def object_info(blob):
    return {
        "source_uri": f"gs://{blob.bucket.name}/{blob.name}",
        "source_generation": str(blob.generation),
        "bytes": blob.size,
        "md5": blob.md5_hash,
    }


def source_descriptor(blob, source):
    metadata = blob.metadata or {}
    result = {**object_info(blob), "source": source}
    if source == "airnow":
        match = re.search(r"HourlyAQObs_(\d{10})_[a-f0-9]{64}\.dat$", blob.name)
        if not match:
            raise ValueError("Unexpected AirNow raw filename")
        result["snapshot_hour_utc"] = (
            datetime.strptime(match[1], "%Y%m%d%H").replace(tzinfo=UTC).isoformat()
        )
    retrieved = metadata.get("first_retrieved_at_utc")
    result.update(
        retrieved_at_utc=retrieved or blob.time_created.isoformat(),
        time_basis="legacy_first_retrieval" if retrieved else "gcs_creation_time",
    )
    return result


def event_descriptor(receipt, event, raw_by_uri):
    raw = raw_by_uri.get(event["raw_uri"])
    if raw is None or str(raw.generation) != str(event["source_generation"]):
        raise ValueError("Receipt references a missing or changed raw object")
    row = source_descriptor(raw, "airnow")
    if event["hour"] != row["snapshot_hour_utc"]:
        raise ValueError("Receipt and raw snapshot hour disagree")
    when = datetime.fromisoformat(event["retrieved_at_utc"])
    if when.tzinfo is None:
        raise ValueError("Receipt retrieval time needs a UTC offset")
    row.update(
        retrieved_at_utc=when.astimezone(UTC).isoformat(),
        time_basis="collector_retrieval",
        receipt_uri=f"gs://{receipt.bucket.name}/{receipt.name}",
        receipt_generation=str(receipt.generation),
    )
    return row


def receipt_event(receipt):
    cached = (receipt.metadata or {}).get("receipt_json")
    if (
        cached
        and base64.b64encode(hashlib.md5(cached.encode()).digest()).decode()
        == receipt.md5_hash
    ):
        return json.loads(cached)
    return json.loads(
        receipt.download_as_bytes(if_generation_match=int(receipt.generation))
    )


def discover(client, bucket, raw_prefixes, source="all"):
    result = []
    for kind, prefix in raw_prefixes.items():
        if source not in ("all", kind):
            continue
        objects = list(client.list_blobs(bucket, prefix=prefix.rstrip("/") + "/"))
        suffix = ".json" if kind == "purpleair" else ".dat"
        raw = {
            f"gs://{bucket}/{b.name}": b
            for b in objects
            if b.name.endswith(suffix) and "/_receipts/" not in b.name
        }
        covered = {}
        if kind == "airnow":
            for receipt in objects:
                if "/_receipts/" not in receipt.name or not receipt.name.endswith(
                    ".json"
                ):
                    continue
                event = receipt_event(receipt)
                row = event_descriptor(receipt, event, raw)
                result.append(row)
                when = datetime.fromisoformat(row["retrieved_at_utc"])
                uri = row["source_uri"]
                covered[uri] = min(covered.get(uri, when), when)
        for uri, blob in raw.items():
            row = source_descriptor(blob, kind)
            # Deploying receipts must not hide an earlier legacy retrieval of
            # the same immutable content. New files already have that first receipt.
            if (
                uri not in covered
                or datetime.fromisoformat(row["retrieved_at_utc"]) < covered[uri]
            ):
                result.append(row)
    return sorted(result, key=lambda r: (r["retrieved_at_utc"], snapshot_id(r)))


def published_ids(client, bucket):
    seen = set()
    for blob in client.list_blobs(bucket, prefix=f"{PREFIX}/_commits/"):
        if blob.name.endswith(".json"):
            commit = json.loads(
                blob.download_as_bytes(if_generation_match=int(blob.generation))
            )
            if commit["contract_version"] == CONTRACT_VERSION:
                seen.update(commit["snapshot_ids"])
    return seen


def pending_sources(sources, seen, max_files, max_bytes):
    selected, total = [], 0
    for row in sources:
        if snapshot_id(row) in seen:
            continue
        if row["bytes"] > 20_000_000:
            raise ValueError("Raw snapshot exceeds the 20 MB framing limit")
        if len(selected) >= max_files or total + row["bytes"] > max_bytes:
            break
        selected.append(row)
        total += row["bytes"]
    return selected


def pending(args, client):
    config = yaml.safe_load((ROOT / "config/settings.yaml").read_text())["gcs"]
    prefixes = {
        s: os.getenv(
            f"AIR_QUALITY_GCS_RAW_{s.upper()}_PREFIX", config[f"raw_{s}_prefix"]
        )
        for s in ("purpleair", "airnow")
    }
    sources = discover(client, args.bucket, prefixes, args.source)
    seen = published_ids(client, args.bucket)
    # A large AirNow backfill must not starve PurpleAir snapshots.
    sources = [s for s in sources if snapshot_id(s) not in seen]
    recent_hours = getattr(args, "recent_hours", 0)
    tiers = [sources]
    if recent_hours:
        boundary = datetime.now(UTC) - timedelta(hours=recent_hours)
        # Interleave within each priority tier. Interleaving whole source queues
        # could let old PurpleAir files displace recent AirNow receipts.
        tiers = [[], []]
        for row in sources:
            old = datetime.fromisoformat(row["retrieved_at_utc"]) < boundary
            tiers[int(old)].append(row)
    sources = [
        row
        for tier in tiers
        for pair in zip_longest(
            [s for s in tier if s["source"] == "purpleair"],
            [s for s in tier if s["source"] == "airnow"],
        )
        for row in pair
        if row is not None
    ]
    return pending_sources(sources, seen, args.max_files, args.max_bytes)


def persist_state(client, state):
    """Persist recovery state before the next external action, not just locally."""
    folder = ROOT / "output/live" / state["batch"]
    save(folder / "submission.json", state)
    client.bucket(state["bucket"]).blob(
        f"{PREFIX}/_runs/{state['batch']}/submission.json"
    ).upload_from_string(json.dumps(state), content_type="application/json")


def package_code(path):
    # Reproducible container build contexts may have Unix-epoch mtimes, outside
    # ZIP's DOS timestamp range. Clamp timestamps without changing code bytes.
    with zipfile.ZipFile(
        path, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False
    ) as archive:
        for name in CODE_FILES:
            archive.write(ROOT / name, name)


def submit(args, client):
    if not re.fullmatch(r"[^\s]+@sha256:[0-9a-f]{64}", args.image or ""):
        raise ValueError("Set --image to the existing immutable Spark image digest")
    batch = f"aq-live-{datetime.now(UTC):%Y%m%d%H%M%S}-{uuid4().hex[:8]}"
    folder = ROOT / "output/live" / batch
    lock = client.bucket(args.bucket).blob(f"{PREFIX}/_locks/normalize.json")
    state = {
        "batch": batch,
        "bucket": args.bucket,
        "scratch": args.scratch,
        "project": args.project,
        "region": args.region,
        "status": "preparing",
        "execution": os.getenv("CLOUD_RUN_EXECUTION"),
        "created_at_utc": datetime.now(UTC).isoformat(),
    }
    lock.upload_from_string(json.dumps(state), if_generation_match=0)
    state["lock_generation"] = str(lock.generation)
    persist_state(client, state)
    sources = pending(args, client)
    if not sources:
        lock.delete(if_generation_match=int(state["lock_generation"]))
        state["status"] = "unchanged"
        persist_state(client, state)
        return {"status": "unchanged"}
    code = {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in CODE_FILES}
    fingerprint = digest(
        {"sources": sources, "code": code, "image": args.image, "runtime": args.runtime}
    )
    prepared = []
    for row in sources:
        original = blob_for(client, row["source_uri"], int(row["source_generation"]))
        original.reload()
        if original.size != row["bytes"] or original.md5_hash != row["md5"]:
            raise ValueError("Raw source changed during preparation")
        name = f"live/inputs/{snapshot_id(row)}/raw"
        target = copy_verified(original, client.bucket(args.scratch).blob(name))
        prepared.append(
            {
                **row,
                "input_uri": f"gs://{args.scratch}/{name}",
                "input_generation": str(target.generation),
            }
        )
    manifest = {
        "sources": prepared,
        "input_fingerprint": fingerprint,
        "contract_version": CONTRACT_VERSION,
        "code_sha256": code,
        "image": args.image,
        "runtime": args.runtime,
    }
    save(folder / "manifest.json", manifest)
    client.bucket(args.bucket).blob(
        f"{PREFIX}/_runs/{batch}/manifest.json"
    ).upload_from_string(json.dumps(manifest), content_type="application/json")
    package = folder / "live_spark.zip"
    package_code(package)
    uris = {}
    for label, path in (
        ("main", ROOT / "spark/run_live.py"),
        ("package", package),
        ("manifest", folder / "manifest.json"),
    ):
        blob = client.bucket(args.scratch).blob(f"live/runs/{batch}/{path.name}")
        blob.upload_from_filename(str(path), if_generation_match=0)
        uris[label] = f"gs://{args.scratch}/{blob.name}"
    output = f"gs://{args.scratch}/live/runs/{batch}/result"
    state.update(output=output, input_fingerprint=fingerprint, status="ready")
    state["request"] = batch_body(
        state, uris, args.image, args.runtime, args.ttl_minutes
    )
    persist_state(client, state)
    result = request(state, state["request"])
    state["status"] = "submitted"
    persist_state(client, state)
    save(folder / "batch.json", result)
    return {"batch": batch, "status": "submitted", "snapshots": len(sources)}


def check_lock(client, state):
    lock = client.bucket(state["bucket"]).blob(f"{PREFIX}/_locks/normalize.json")
    lock.reload()
    if (
        str(lock.generation) != state["lock_generation"]
        or json.loads(lock.download_as_text())["batch"] != state["batch"]
    ):
        raise ValueError("Publication lock belongs to another batch")
    return lock


def finalize(args, client):
    folder = ROOT / "output/live" / args.batch
    state = json.loads((folder / "submission.json").read_text())
    commit_blob = client.bucket(state["bucket"]).blob(
        f"{PREFIX}/_commits/{args.batch}.json"
    )
    if commit_blob.exists():
        commit = json.loads(commit_blob.download_as_text())
        save(folder / "commit.json", commit)
        lock = client.bucket(state["bucket"]).blob(f"{PREFIX}/_locks/normalize.json")
        if lock.exists():
            lock.reload()
            if str(lock.generation) == state["lock_generation"]:
                check_lock(client, state).delete(
                    if_generation_match=int(lock.generation)
                )
        state["status"] = "published"
        persist_state(client, state)
        return {"status": "already_published", "batch": args.batch}
    batch = request(state)
    save(folder / "batch.json", batch)
    if batch["state"] != "SUCCEEDED":
        raise ValueError(f"Batch is {batch['state']}; no output published")
    lock = check_lock(client, state)
    metrics = json.loads(
        blob_for(client, state["output"] + "/metrics.json").download_as_text()
    )
    manifest = json.loads((folder / "manifest.json").read_text())
    ids = sorted(snapshot_id(r) for r in manifest["sources"])
    if (
        metrics["status"] != "verified"
        or metrics["input_fingerprint"] != state["input_fingerprint"]
        or metrics["snapshot_count"] != len(ids)
        or sorted(
            r["snapshot_id"]
            for r in metrics["counts"]
            if r["record_type"] == "snapshot"
        )
        != ids
        or sum(r["rows"] for r in metrics["counts"]) != metrics["row_count"]
    ):
        raise ValueError("Incomplete or mismatched Spark result")
    files = []
    for item in metrics["parquet_files"]:
        if not item["uri"].startswith(state["output"] + "/data/"):
            raise ValueError("Output escaped the batch directory")
        name = item["uri"].removeprefix(state["output"] + "/data/")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+\.parquet", name):
            raise ValueError("Unexpected Parquet filename")
        source = blob_for(client, item["uri"])
        source.reload()
        if source.size != item["bytes"]:
            raise ValueError("Spark output size changed")
        target = client.bucket(state["bucket"]).blob(
            f"{PREFIX}/batches/{args.batch}/{name}"
        )
        copied = copy_verified(source, target)
        files.append(
            {
                "uri": f"gs://{state['bucket']}/{copied.name}",
                "generation": str(copied.generation),
                "bytes": copied.size,
                "md5": copied.md5_hash,
            }
        )
    if not files:
        raise ValueError("No Parquet output")
    commit = {
        **metrics,
        "files": files,
        "batch": args.batch,
        "snapshot_ids": ids,
        "contract_version": CONTRACT_VERSION,
        "sources": manifest["sources"],
        "code_fingerprint": state["input_fingerprint"],
    }
    for name in ("manifest.json", "batch.json"):
        target = client.bucket(state["bucket"]).blob(
            f"{PREFIX}/_runs/{args.batch}/{name}"
        )
        target.upload_from_filename(str(folder / name))
    # Preserve the exact driver package beyond the scratch bucket's lifecycle.
    code_source = client.bucket(state["scratch"]).blob(
        f"live/runs/{args.batch}/live_spark.zip"
    )
    code_target = client.bucket(state["bucket"]).blob(
        f"{PREFIX}/_runs/{args.batch}/live_spark.zip"
    )
    code_artifact = copy_verified(code_source, code_target)
    commit["code_artifact"] = {
        "uri": f"gs://{state['bucket']}/{code_artifact.name}",
        "generation": str(code_artifact.generation),
        "md5": code_artifact.md5_hash,
    }
    commit_blob.upload_from_string(
        json.dumps(commit, sort_keys=True),
        content_type="application/json",
        if_generation_match=0,
    )
    save(folder / "commit.json", commit)
    state["status"] = "published"
    persist_state(client, state)
    lock.delete(if_generation_match=int(state["lock_generation"]))
    return {"status": "published", "batch": args.batch, "rows": metrics["row_count"]}


def release_failed(args, client):
    state = json.loads(
        (ROOT / "output/live" / args.batch / "submission.json").read_text()
    )
    try:
        batch = request(state)
    except BatchNotFound:
        if state["status"] not in {"preparing", "ready"}:
            raise ValueError(
                "A submitted batch cannot be retired just because it is absent"
            ) from None
    else:
        if batch["state"] not in {"FAILED", "CANCELLED"}:
            raise ValueError("Only a FAILED/CANCELLED batch may release its lock")
    check_lock(client, state).delete(if_generation_match=int(state["lock_generation"]))
    state["status"] = "failed_lock_released"
    persist_state(client, state)
    return {"status": "failed_lock_released", "batch": args.batch}


def main():
    environment()
    config = settings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["plan", "submit", "finalize", "release-failed"]
    )
    parser.add_argument(
        "--source", choices=["all", "purpleair", "airnow"], default="all"
    )
    parser.add_argument("--batch")
    parser.add_argument("--bucket", default=config["bucket"])
    parser.add_argument("--project", default=config["project"])
    parser.add_argument("--scratch")
    parser.add_argument("--region", default="us-central1")
    parser.add_argument("--image", default=os.getenv("AIR_QUALITY_SPARK_IMAGE"))
    parser.add_argument("--runtime", default="2.2")
    parser.add_argument("--max-files", type=int, default=100)
    parser.add_argument("--max-bytes", type=int, default=100_000_000)
    parser.add_argument("--ttl-minutes", type=int, default=20)
    parser.add_argument("--recent-hours", type=int, default=0)
    args = parser.parse_args()
    args.scratch = args.scratch or f"{args.project}-aq-spark-scratch"
    if (
        not 1 <= args.max_files <= 1000
        or not 20_000_000 <= args.max_bytes <= 500_000_000
    ):
        parser.error("Use 1–1000 files and 20–500 MB per bounded batch")
    if not 10 <= args.ttl_minutes <= 60:
        parser.error("TTL must be between 10 and 60 minutes")
    if args.action in {"finalize", "release-failed"} and not re.fullmatch(
        r"aq-live-[0-9]{14}-[a-f0-9]{8}", args.batch or ""
    ):
        parser.error("Supply the batch ID returned by submit")
    from google.cloud import storage

    with storage.Client(project=args.project) as client:
        if args.action == "plan":
            rows = pending(args, client)
            result = {
                "status": "planned",
                "snapshots": len(rows),
                "bytes": sum(r["bytes"] for r in rows),
                "sources": rows,
            }
        else:
            result = {
                "submit": submit,
                "finalize": finalize,
                "release-failed": release_failed,
            }[args.action](args, client)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
