"""Capture aggregate Snowflake EDA evidence and replay the report offline."""

import argparse
import csv
import gzip
import json
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import yaml

from analysis.calibration import ROOT, encoded, sha, utc
from warehouse.connection import connect, environment, settings
from warehouse.mcp_tools import output_value

SQL = Path(__file__).resolve().parent
HISTORY = ROOT / "output/history/coverage_final.json"
SCALE = ROOT / "output/spark/reconciliation.csv"
VENUES = ROOT / "output/venues/venue_monitor_mapping.csv"
CALIBRATION = ROOT / "output/calibration/metrics.json"
HISTOGRAM = (
    "negative",
    "zero",
    "below_0_1",
    "below_1",
    "below_10",
    "below_100",
    "below_1000",
    "at_least_1000",
)


def read_json(path):
    return json.loads(path.read_bytes())


def read_csv(path):
    with path.open(newline="") as file:
        return list(csv.DictReader(file))


def airnow_counts(profile):
    grouped = defaultdict(Counter)
    for row in profile:
        grouped[row["pollutant"]].update(
            {
                key: row[key] or 0
                for key in (
                    "station_hours",
                    "usable_concentration",
                    "aqi_only",
                    "blank",
                    "withdrawn",
                    "negative_raw",
                    "changed_station_hours",
                    "repeated_station_hours",
                )
            }
        )
    return dict(sorted(grouped.items()))


def query(cursor, name, db, params=()):
    sql = (SQL / f"{name}.sql").read_text().format(db=db)
    cursor.execute(sql, params)
    keys = [col[0].lower() for col in cursor.description]
    data = [
        {key: output_value(key, value) for key, value in zip(keys, row, strict=True)}
        for row in cursor.fetchall()
    ]
    print(f"{name}: {len(data):,} output rows", flush=True)
    return data, {"query_id": cursor.sfqid, "sql_sha256": sha(sql.encode())}


def verify(bundle):
    historical = bundle["historical"]
    if historical["status"] != "verified":
        raise ValueError(
            "Historical archive must be reconciled before generating the EDA"
        )
    all_years = Counter()
    annual = Counter()
    for row in bundle["epa"]:
        if row["row_count"] != (row["missing"] or 0) + sum(
            row[key] or 0 for key in HISTOGRAM
        ):
            raise ValueError("EPA bins do not cover every measurement in the profile")
        if row["archive_year"] is None:
            all_years[row["parameter_code"]] += row["row_count"]
        else:
            annual[row["archive_year"], row["parameter_code"]] += row["row_count"]
    expected = {
        (r["year"], r["parameter_code"]): r["row_count"] for r in historical["annual"]
    }
    if dict(annual) != expected or sum(all_years.values()) != historical["loaded_rows"]:
        raise ValueError("EPA profile disagrees with the verified warehouse load")
    expected_totals = Counter()
    for (_, parameter), count in annual.items():
        expected_totals[parameter] += count
    if all_years != expected_totals:
        raise ValueError("EPA all-years rows disagree with annual rows")
    if any(r["eligible_hours"] > r["observed_hours"] for r in bundle["chicago"]):
        raise ValueError("Chicago eligible hours exceed observed hours")


def read_snapshot(path):
    data = path.read_bytes()
    if sha(data) != path.with_suffix(".gz.sha256").read_text().strip():
        raise ValueError("EDA snapshot checksum mismatch")
    bundle = json.loads(gzip.decompress(data))
    if bundle["version"] != 1:
        raise ValueError("Unsupported EDA snapshot version")
    verify(bundle)
    return bundle


def capture(path, cutoff, calibration, refresh_from=None):
    if path.exists():
        raise FileExistsError(
            "Use a new EDA snapshot path to preserve existing evidence"
        )
    strategy = yaml.safe_load((ROOT / "config/collection_strategy.yaml").read_text())
    campaign = strategy["purpleair"]
    start, stop = (
        utc(campaign[k]) for k in ("planned_first_poll_utc", "stop_after_utc")
    )
    cutoff = min(utc(cutoff) if cutoff else datetime.now(UTC), stop, datetime.now(UTC))
    if cutoff <= start:
        raise ValueError("The live cutoff must be after the campaign starts")

    history = read_json(HISTORY)
    source = read_snapshot(refresh_from) if refresh_from else None
    if source and source["historical"]["evidence_sha256"] != sha(HISTORY.read_bytes()):
        raise ValueError(
            "Historical evidence changed. Capture the archive profile again."
        )
    bundle = {
        "version": 1,
        "historical": {
            "status": history["status"],
            "loaded_rows": history["loaded_rows"],
            "loaded_years": history["loaded_years"],
            "checked_at_utc": history["checked_at_utc"],
            "annual": history["warehouse_by_year_pollutant"],
            "evidence_sha256": sha(HISTORY.read_bytes()),
        },
        "scale": read_csv(SCALE),
        "venue_mappings": read_csv(VENUES),
        "venue_locations": read_csv(ROOT / "analysis/venues.csv"),
        "calibration": read_json(calibration),
        "calibration_path": str(calibration.resolve().relative_to(ROOT)),
        "campaign": {
            "start_utc": start.isoformat(),
            "stop_utc": stop.isoformat(),
            "cutoff_utc": cutoff.isoformat(),
            "sensor_ids": campaign["sensor_ids"],
        },
        "queries": {},
    }

    environment(ROOT / ".env")
    config = {**settings(), "role": "AQ_LOADER", "query_tag": "air-quality:S25:eda"}
    with connect(config) as connection, connection.cursor() as cursor:
        cursor.execute("USE SECONDARY ROLES NONE")
        for name in ("epa", "chicago"):
            if source:
                bundle[name], bundle["queries"][name] = (
                    source[name],
                    source["queries"][name],
                )
            else:
                bundle[name], bundle["queries"][name] = query(
                    cursor, name, config["database"]
                )
        raw, bundle["queries"]["live"] = query(
            cursor,
            "live",
            config["database"],
            tuple(t.replace(tzinfo=None).isoformat(sep=" ") for t in (start, cutoff)),
        )
    live = {}
    for row in raw:
        payload = row["payload"]
        record = json.loads(payload) if isinstance(payload, str) else payload
        live.setdefault(row["dataset"], []).append(
            {k.lower(): v for k, v in record.items()}
        )
    for records in live.values():
        records.sort(key=encoded)
    bundle["live"] = live
    verify(bundle)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = gzip.compress(encoded(bundle), mtime=0)
    with path.open("xb") as file:
        file.write(data)
    path.with_suffix(".gz.sha256").write_text(sha(data) + "\n")
    return bundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--extract", action="store_true")
    parser.add_argument("--capture-only", action="store_true")
    parser.add_argument("--refresh-from", type=Path)
    parser.add_argument("--cutoff-utc")
    parser.add_argument("--calibration-metrics", type=Path, default=CALIBRATION)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--report", type=Path, default=ROOT / "docs/eda_final.md")
    args = parser.parse_args()
    bundle = (
        capture(
            args.snapshot, args.cutoff_utc, args.calibration_metrics, args.refresh_from
        )
        if args.extract
        else read_snapshot(args.snapshot)
    )
    if not args.capture_only:
        from analysis.eda.report import publish

        publish(bundle, args.snapshot, args.output or args.snapshot.parent, args.report)
    print(f"Verified EDA snapshot: {args.snapshot}")


if __name__ == "__main__":
    main()
