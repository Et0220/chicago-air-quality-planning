"""Hourly live controller: recover, normalize a bounded batch, publish, and load.

All recovery state lives in GCS. Raw snapshots are selected by immutable identity;
recent snapshots take priority while spare capacity drains the historical backlog.
"""

import argparse
import json
import os
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

import google.auth
from google.api_core.exceptions import PreconditionFailed
from google.auth.transport.requests import AuthorizedSession

from spark import cloud_live
from spark.cloud_epa import save
from spark.dataproc_api import BatchNotFound, request
from spark.live_contract import PREFIX
from warehouse import live, silver
from warehouse.connection import connect, environment


class Busy(RuntimeError):
    pass


def read_json(blob):
    blob.reload()
    return json.loads(blob.download_as_bytes(if_generation_match=int(blob.generation)))


def execution_completed(args, execution):
    """Only an observed terminal Cloud Run execution can lose its lease."""
    if not execution or not execution.startswith("aq-live-sync-"):
        return None
    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    url = (
        f"https://run.googleapis.com/v2/projects/{args.project}/locations/"
        f"{args.region}/jobs/aq-live-sync/executions/{execution}"
    )
    with AuthorizedSession(credentials) as session:
        response = session.get(url, timeout=30)
        response.raise_for_status()
        completed = response.json().get("completionTime")
    return (
        datetime.fromisoformat(completed.replace("Z", "+00:00")) if completed else None
    )


@contextmanager
def controller_lease(args, client):
    lock = client.bucket(args.bucket).blob(f"{PREFIX}/_locks/controller.json")
    owner = os.getenv("CLOUD_RUN_EXECUTION") or f"local-{uuid4()}"
    value = {"execution": owner, "created_at_utc": datetime.now(UTC).isoformat()}
    try:
        lock.upload_from_string(json.dumps(value), if_generation_match=0)
    except PreconditionFailed:
        previous = read_json(lock)
        completed = execution_completed(args, previous.get("execution"))
        # SQL statement + queue timeouts total 660s. Wait longer before clearing
        # the same dead owner's SQL mutex; never steal an active or unknown lock.
        if completed is None or (datetime.now(UTC) - completed).total_seconds() < 720:
            raise Busy(
                "Previous controller is active, unknown, or still draining SQL"
            ) from None
        sql_locks = []
        for layer in ("bronze", "silver"):
            sql_lock = client.bucket(args.bucket).blob(
                f"{PREFIX}/_locks/snowflake-{layer}.json"
            )
            if sql_lock.exists():
                old_sql = read_json(sql_lock)
                if old_sql.get("execution") != previous.get("execution"):
                    raise Busy("Warehouse mutex belongs to a different owner")
                sql_locks.append((sql_lock, int(sql_lock.generation)))
        for sql_lock, sql_generation in sql_locks:
            sql_lock.delete(if_generation_match=sql_generation)
        lock.delete(if_generation_match=int(lock.generation))
        lock.upload_from_string(json.dumps(value), if_generation_match=0)
    generation = int(lock.generation)
    try:
        yield owner
    finally:
        lock.delete(if_generation_match=generation)


def resume_state(args, client):
    lock = client.bucket(args.bucket).blob(f"{PREFIX}/_locks/normalize.json")
    if not lock.exists():
        return None
    locked = read_json(lock)
    batch = locked["batch"]
    blob = client.bucket(args.bucket).blob(f"{PREFIX}/_runs/{batch}/submission.json")
    state = (
        read_json(blob)
        if blob.exists()
        else {**locked, "lock_generation": str(lock.generation)}
    )
    if not all(k in state for k in ("project", "region", "scratch", "status")):
        raise Busy("Legacy manual batch requires its original submission record")
    if state.get("execution") != os.getenv("CLOUD_RUN_EXECUTION"):
        if execution_completed(args, state.get("execution")) is None:
            raise Busy("Normalization is owned by another active or unknown execution")
    folder = cloud_live.ROOT / "output/live" / batch
    save(folder / "submission.json", state)
    manifest = client.bucket(args.bucket).blob(f"{PREFIX}/_runs/{batch}/manifest.json")
    if manifest.exists():
        save(folder / "manifest.json", read_json(manifest))
    return state


def finish_batch(args, client, state, deadline):
    args.batch = state["batch"]
    commit = client.bucket(args.bucket).blob(f"{PREFIX}/_commits/{args.batch}.json")
    if commit.exists():
        return cloud_live.finalize(args, client)
    last_status = None
    while time.monotonic() < deadline:
        try:
            batch = request(state)
        except BatchNotFound:
            if state["status"] == "preparing":
                return cloud_live.release_failed(args, client)
            if state["status"] == "ready" and state.get("request"):
                # The API may have accepted a previous timed-out POST. The stable
                # batch ID/request ID makes replay safe after a confirmed 404.
                request(state, state["request"])
                state["status"] = "submitted"
                cloud_live.persist_state(client, state)
                continue
            raise
        status = batch["state"]
        if status != last_status:
            print(
                json.dumps(
                    {
                        "event": "live_dataproc_state",
                        "batch": args.batch,
                        "state": status,
                    }
                ),
                flush=True,
            )
            last_status = status
        if status == "SUCCEEDED":
            return cloud_live.finalize(args, client)
        if status in {"FAILED", "CANCELLED"}:
            cloud_live.release_failed(args, client)
            raise RuntimeError(f"Dataproc batch {args.batch} ended {status}")
        time.sleep(min(args.poll_seconds, max(0, deadline - time.monotonic())))
    raise TimeoutError(
        "Controller deadline reached; persisted batch will resume next run"
    )


def sync_published(client, config):
    # Avoid verifying/copying every already-loaded historical batch each hour.
    with connect(config) as conn, conn.cursor() as cur:
        loaded = {
            r[0] for r in cur.execute("SELECT batch FROM LIVE_LOAD_BATCH").fetchall()
        }
    batches = sorted(
        b.name.rsplit("/", 1)[-1][:-5]
        for b in client.list_blobs(config["bucket"], prefix=f"{PREFIX}/_commits/")
        if b.name.endswith(".json")
    )
    return [
        live.load(client, config, batch) for batch in batches if batch not in loaded
    ]


def run(args, client, config):
    started = datetime.now(UTC)
    report = {
        "event": "live_pipeline",
        "started_at_utc": started.isoformat(),
        "execution": os.getenv("CLOUD_RUN_EXECUTION"),
        "loads": [],
    }
    try:
        with controller_lease(args, client):
            report["loads"].extend(sync_published(client, config))
            # Refresh published data even when the next Spark job fails or stalls.
            report["silver_before"] = silver.refresh(client)
            if getattr(args, "silver_only", False):
                report["status"] = "success"
                return report
            state = resume_state(args, client)
            if state is None:
                submission = cloud_live.submit(args, client)
                report["submission"] = submission
                if submission["status"] != "unchanged":
                    state = json.loads(
                        (
                            cloud_live.ROOT
                            / "output/live"
                            / submission["batch"]
                            / "submission.json"
                        ).read_text()
                    )
            if state is not None:
                report["normalization"] = finish_batch(
                    args, client, state, time.monotonic() + args.timeout_seconds
                )
                if report["normalization"]["status"] == "failed_lock_released":
                    # A dead preparation never submitted Spark. Recover it and
                    # make one bounded fresh attempt in this same cycle.
                    report["recovered_preparation"] = state["batch"]
                    submission = cloud_live.submit(args, client)
                    report["submission"] = submission
                    if submission["status"] != "unchanged":
                        state = json.loads(
                            (
                                cloud_live.ROOT
                                / "output/live"
                                / submission["batch"]
                                / "submission.json"
                            ).read_text()
                        )
                        report["normalization"] = finish_batch(
                            args, client, state, time.monotonic() + args.timeout_seconds
                        )
                report["loads"].extend(sync_published(client, config))
                report["silver_after"] = silver.refresh(client)
                manifest_path = (
                    cloud_live.ROOT / "output/live" / state["batch"] / "manifest.json"
                )
                if manifest_path.exists():
                    sources = json.loads(manifest_path.read_text())["sources"]
                    report["snapshots_by_source"] = {
                        kind: sum(r["source"] == kind for r in sources)
                        for kind in ("purpleair", "airnow")
                    }
                    latest = max(
                        datetime.fromisoformat(r["retrieved_at_utc"]) for r in sources
                    )
                    report["latest_snapshot_retrieved_at_utc"] = latest.isoformat()
                    report["latest_snapshot_to_completed_seconds"] = (
                        datetime.now(UTC) - latest
                    ).total_seconds()
            report["status"] = "success"
    except Busy as exc:
        report.update(status="busy", message=str(exc))
    except Exception as exc:
        report.update(
            status="failed", error_type=type(exc).__name__, message=str(exc)[:1500]
        )
        raise
    finally:
        report["completed_at_utc"] = datetime.now(UTC).isoformat()
        report["controller_seconds"] = (datetime.now(UTC) - started).total_seconds()
        name = report["execution"] or str(uuid4())
        client.bucket(args.bucket).blob(
            f"{PREFIX}/_controller/{name}.json"
        ).upload_from_string(json.dumps(report), content_type="application/json")
        print(json.dumps(report), flush=True)
    return report


def main():
    environment()
    config = live.schema_config()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--max-files",
        type=int,
        default=int(os.getenv("AIR_QUALITY_LIVE_MAX_FILES", "200")),
    )
    parser.add_argument("--max-bytes", type=int, default=200_000_000)
    parser.add_argument("--recent-hours", type=int, default=2)
    parser.add_argument("--poll-seconds", type=int, default=15)
    parser.add_argument("--timeout-seconds", type=int, default=2400)
    parser.add_argument("--silver-only", action="store_true")
    args = parser.parse_args()
    if (
        not 1 <= args.max_files <= 200
        or not 20_000_000 <= args.max_bytes <= 200_000_000
    ):
        parser.error("Each controller cycle is capped at 200 snapshots / 200 MB")
    args.bucket, args.project = config["bucket"], config["project"]
    args.region = os.getenv("AIR_QUALITY_GCP_REGION", "us-central1")
    args.scratch = f"{args.project}-aq-spark-scratch"
    args.image = os.getenv("AIR_QUALITY_SPARK_IMAGE")
    args.runtime, args.source, args.ttl_minutes = "2.2", "all", 20
    from google.cloud import storage

    with storage.Client(project=args.project) as client:
        run(args, client, config)


if __name__ == "__main__":
    main()
