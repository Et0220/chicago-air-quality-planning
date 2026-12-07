"""Bounded, resumable annual EPA normalization and serialized warehouse loading."""

import argparse
import csv
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from types import SimpleNamespace

import google.auth
from google.auth.transport.requests import AuthorizedSession
from google.cloud import storage

from spark import cloud_epa
from spark.dataproc_api import request
from warehouse.connection import environment, settings
from warehouse.load import load
from warehouse.manifest import year_lock

ROOT = cloud_epa.ROOT


def dcu_limit_from(metrics, region="us-central1"):
    for metric in metrics.get("metrics", []):
        if metric["metric"] != "dataproc.googleapis.com/data_compute_units":
            continue
        default = None
        for limit in metric.get("consumerQuotaLimits", []):
            for bucket in limit.get("quotaBuckets", []):
                dimensions = bucket.get("dimensions", {})
                if dimensions.get("region") == region:
                    return int(bucket["effectiveLimit"])
                if not dimensions:
                    default = int(bucket["effectiveLimit"])
        if default is not None:
            return default
    raise ValueError("Cannot determine Dataproc DCU capacity")


def check_capacity(cfg, workers, executors):
    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    with AuthorizedSession(credentials) as session:
        response = session.get(
            "https://cloudresourcemanager.googleapis.com/v1/projects/" + cfg["project"],
            timeout=30,
        )
        response.raise_for_status()
        number = response.json()["projectNumber"]
        response = session.get(
            f"https://serviceusage.googleapis.com/v1beta1/projects/{number}/services/"
            "dataproc.googleapis.com/consumerQuotaMetrics",
            params={"view": "FULL", "pageSize": 200},
            timeout=30,
        )
        response.raise_for_status()
        metrics = response.json()
    capacity = dcu_limit_from(metrics)
    required = 4 * (executors + 1) * workers + 12
    if capacity != -1 and required > capacity:
        raise ValueError(
            f"{workers} workers plus live processing need {required} DCUs; "
            f"regional limit is {capacity}. Reduce historical concurrency."
        )
    return {
        "regional_dcu_limit": capacity,
        "reserved_live_dcu": 12,
        "required_dcu": required,
    }


def parse_years(value):
    result = set()
    for token in value.split(","):
        bounds = token.split("-")
        if len(bounds) == 1:
            result.add(int(bounds[0]))
        elif len(bounds) == 2:
            first, last = map(int, bounds)
            if first > last:
                raise ValueError("Year range is reversed")
            result.update(range(first, last + 1))
        else:
            raise ValueError("Use comma-separated years or inclusive year ranges")
    if not result or min(result) < 1990 or max(result) > datetime.now(UTC).year:
        raise ValueError("Years must be within the published project history")
    return sorted(result, reverse=True)


def active_state(client, cfg, year, fingerprint):
    lock = client.bucket(cfg["bucket"]).blob(f"{cfg['prefix']}/_locks/{year}.json")
    if not lock.exists():
        return None
    lock.reload()
    owner = json.loads(lock.download_as_bytes(if_generation_match=int(lock.generation)))
    batch = owner.get("batch", "")
    if not re.fullmatch(rf"aq-s12-{year}-\d{{14}}", batch):
        raise RuntimeError(f"Year {year} is held by another warehouse operation")
    folder = ROOT / "output/spark" / batch
    state_blob = client.bucket(cfg["bucket"]).blob(
        f"{cfg['prefix']}/_runs/{batch}/submission.json"
    )
    if state_blob.exists():
        state = json.loads(state_blob.download_as_bytes())
    else:
        state = json.loads((folder / "submission.json").read_text())
    if (
        state["input_fingerprint"] != fingerprint
        or state["lock_generation"] != str(lock.generation)
        or state["year"] != year
        or state["bucket"] != cfg["bucket"]
        or state["project"] != cfg["project"]
        or state["batch"] != batch
    ):
        raise ValueError("Active batch identity differs from the requested backfill")
    cloud_epa.save(folder / "submission.json", state)
    if not (folder / "manifest.json").exists():
        manifest = cloud_epa.blob_for(
            client, state["request"]["pysparkBatch"]["fileUris"][0]
        )
        cloud_epa.save(
            folder / "manifest.json", json.loads(manifest.download_as_bytes())
        )
    return state


def process_year(args, cfg, sources, warehouse_mutex, progress, stop):
    try:
        return _process_year(args, cfg, sources, warehouse_mutex, progress, stop)
    except BaseException:
        stop.set()
        raise


def _process_year(args, cfg, sources, warehouse_mutex, progress, stop):
    if stop.is_set():
        return {"status": "not_started"}
    identity = cloud_epa.fingerprint(sources, args.image, args.runtime)
    with storage.Client(project=cfg["project"]) as client:
        state = active_state(client, cfg, args.year, identity)
        if state:
            args.batch = state["batch"]
            progress(args.year, "resuming", batch=args.batch)
            state = cloud_epa.resume(args, client)
        else:
            progress(args.year, "preparing")
            state = cloud_epa.submit(args, client, sources)
            args.batch = state["batch"]
        if state["status"] != "unchanged":
            deadline = time.monotonic() + (args.ttl_minutes + 10) * 60
            last = None
            while time.monotonic() < deadline:
                batch = request(state)
                status = batch["state"]
                if status != last:
                    progress(args.year, status.lower(), batch=args.batch)
                    last = status
                if status == "SUCCEEDED":
                    try:
                        commit = cloud_epa.finalize(args, client)
                    except ValueError as exc:
                        if "Final usage is not available" not in str(exc):
                            raise
                    else:
                        progress(
                            args.year,
                            "curated",
                            batch=args.batch,
                            rows=sum(r["output_rows"] for r in commit["sources"]),
                            compute_and_shuffle_usd_estimate=commit[
                                "compute_and_shuffle_usd_estimate"
                            ],
                        )
                        break
                elif status in {"FAILED", "CANCELLED"}:
                    cloud_epa.release_failed(args, client)
                    raise RuntimeError(
                        f"{args.batch}: {status}: {batch.get('stateMessage')}"
                    )
                time.sleep(30)
            else:
                raise TimeoutError(
                    f"{args.batch} still requires terminal-state recovery"
                )
        progress(args.year, "waiting_for_warehouse", batch=args.batch)
        with warehouse_mutex:
            progress(args.year, "loading", batch=args.batch)
            result = load(client, cfg, args.year)
        progress(args.year, "verified", batch=args.batch, warehouse=result)
        return result


def main():
    environment()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--years", required=True)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--ttl-minutes", type=int, default=60)
    parser.add_argument("--executors", type=int, choices=[2, 3], default=3)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.workers <= 4 or not 10 <= args.ttl_minutes <= 120:
        parser.error("Use 1–4 workers and a 10–120 minute job TTL")
    years = parse_years(args.years)
    cfg = settings()
    image = os.environ.get("AIR_QUALITY_SPARK_IMAGE")
    if not re.fullmatch(r"[^\s]+@sha256:[0-9a-f]{64}", image or ""):
        parser.error("AIR_QUALITY_SPARK_IMAGE must be an immutable digest")
    evidence = json.loads((ROOT / "output/epa/stage_verification.json").read_text())
    with (ROOT / "output/epa/manifest.csv").open() as stream:
        catalog = list(csv.DictReader(stream))
    selected = {y: cloud_epa.selected_sources(evidence, catalog, y) for y in years}
    summary = {
        "started_at_utc": datetime.now(UTC).isoformat(),
        "workers": args.workers,
        "executors_per_job": args.executors,
        "ttl_minutes": args.ttl_minutes,
        "image": image,
        "input_rows": sum(r["staged_rows"] for s in selected.values() for r in s),
        "compute_ttl_estimate_usd": (
            len(years) * 4 * (args.executors + 1) * args.ttl_minutes / 60 * 0.06
        ),
        "cost_note": (
            "TTL estimate only; excludes shuffle, storage, egress and Snowflake."
        ),
        "years": {str(y): {"status": "planned"} for y in years},
        "status": "planned",
    }
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    path = ROOT / f"output/history/runs/{stamp}.json"
    cloud_epa.save(path, summary)
    if not args.execute:
        print(json.dumps(summary))
        return
    summary["capacity"] = check_capacity(cfg, args.workers, args.executors)
    mutex, warehouse_mutex, stop = threading.Lock(), threading.Lock(), threading.Event()
    failures = []
    with storage.Client(project=cfg["project"]) as control:

        def persist():
            cloud_epa.save(path, summary)
            cloud_epa.save(ROOT / "output/history/latest_run.json", summary)
            control.bucket(cfg["bucket"]).blob(
                f"{cfg['prefix']}/_backfill/{stamp}.json"
            ).upload_from_string(json.dumps(summary), content_type="application/json")

        def progress(year, status, **details):
            with mutex:
                summary["years"][str(year)].update(
                    status=status,
                    updated_at_utc=datetime.now(UTC).isoformat(),
                    **details,
                )
                persist()
                print(
                    json.dumps(
                        {"year": year, "status": status, "batch": details.get("batch")}
                    ),
                    flush=True,
                )

        with year_lock(
            control, cfg["bucket"], cfg["prefix"], "s12-backfill-controller"
        ):
            summary["status"] = "running"
            persist()
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                futures = {}
                for year in years:
                    job = SimpleNamespace(
                        year=year,
                        project=cfg["project"],
                        bucket=cfg["bucket"],
                        curated_prefix=cfg["prefix"],
                        scratch=cfg["project"] + "-aq-spark-scratch",
                        region="us-central1",
                        image=image,
                        runtime="2.2",
                        ttl_minutes=args.ttl_minutes,
                        executors=args.executors,
                        action="release-failed",
                    )
                    futures[
                        pool.submit(
                            process_year,
                            job,
                            cfg,
                            selected[year],
                            warehouse_mutex,
                            progress,
                            stop,
                        )
                    ] = year
                for future in as_completed(futures):
                    year = futures[future]
                    try:
                        result = future.result()
                        if result["status"] == "not_started":
                            progress(year, "not_started")
                    except Exception as exc:
                        stop.set()
                        failures.append(year)
                        progress(
                            year,
                            "failed",
                            error_type=type(exc).__name__,
                            error=str(exc)[:1500],
                        )
            summary.update(
                status="failed" if failures else "verified",
                completed_at_utc=datetime.now(UTC).isoformat(),
                failed_years=failures,
            )
            persist()
    print(
        json.dumps(
            {"status": summary["status"], "report": str(path), "failed_years": failures}
        )
    )
    if failures:
        raise RuntimeError(
            "Backfill stopped new work after a failed year; see saved evidence"
        )


if __name__ == "__main__":
    main()
