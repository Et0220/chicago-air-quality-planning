"""S17: freeze one Silver statement, match fixed sites, evaluate paired hours.

Default execution is offline and reproduces the retained snapshot. --extract
uses SELECT only and refuses to replace an existing snapshot. No local model
is fitted: the published EPA correction is already materialized in Silver.
"""

import argparse
import csv
import gzip
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from statistics import fmean

import yaml

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SNAPSHOT = ROOT / "output/calibration/snapshot.json.gz"


def encoded(value):
    return (
        json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n"
    ).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def utc(value):
    # Snowflake TIMESTAMP_NTZ values in this contract are explicitly UTC.
    result = datetime.fromisoformat(value)
    return (
        result.replace(tzinfo=UTC) if result.tzinfo is None else result.astimezone(UTC)
    )


def hour(value):
    result = utc(value)
    if result.minute or result.second or result.microsecond:
        raise ValueError("Expected an exact UTC begin-hour")
    return result.isoformat()


def position(row):
    lat, lon = row.get("latitude"), row.get("longitude")
    if not all(isinstance(x, (int, float)) and math.isfinite(x) for x in (lat, lon)):
        return None
    return (lat, lon) if -90 <= lat <= 90 and -180 <= lon <= 180 else None


def distance(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2
    h += math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(min(1, max(0, h))))


def policy_bundle():
    paths = ["config/calibration.yaml", "config/collection_strategy.yaml"]
    cfg = yaml.safe_load((ROOT / paths[0]).read_text())
    collection = yaml.safe_load((ROOT / paths[1]).read_text())
    paths += [cfg["sensor_baseline"], cfg["reference_baseline"]]
    cfg.update(
        start_utc=collection["purpleair"]["planned_first_poll_utc"],
        end_utc=collection["purpleair"]["stop_after_utc"],
        sensor_ids=collection["purpleair"]["sensor_ids"],
        primary_km=collection["study_scope"]["primary_pair_distance_km_max"],
        exploratory_km=collection["study_scope"]["exploratory_pair_distance_km_max"],
    )
    return {
        "policy": cfg,
        "sensors": json.loads((ROOT / cfg["sensor_baseline"]).read_text()),
        "references": json.loads((ROOT / cfg["reference_baseline"]).read_text()),
        "policy_source_sha256": {p: sha((ROOT / p).read_bytes()) for p in paths},
    }


def validate_policy(bundle):
    p = bundle["policy"]
    start, split, end = map(utc, (p["start_utc"], p["holdout_start_utc"], p["end_utc"]))
    if not start < split < end or split != split.replace(
        hour=0, minute=0, second=0, microsecond=0
    ):
        raise ValueError("Train/holdout must be separated at a UTC date boundary")
    if p["local_adjustment"] != "disabled" or p["split_timezone"] != "UTC":
        raise ValueError("This version evaluates the fixed EPA correction only")
    if not 0 < p["primary_km"] < p["exploratory_km"]:
        raise ValueError("Invalid distance strata")
    if len(set(p["sensor_ids"])) != len(p["sensor_ids"]):
        raise ValueError("Duplicate cohort sensor")
    unique_index(bundle["sensors"], ("sensor_id",))
    unique_index(bundle["references"], ("site_id",))
    for r in bundle["references"]:
        if any(utc(t) >= start for t in r["hours"]):
            raise ValueError("Reference eligibility must use pre-campaign hours only")
        if len(set(r["hours"])) != r["valid_pm25_hours"]:
            raise ValueError("Reference baseline count mismatch")


def extract(path):
    from warehouse.connection import connect, environment, settings
    from warehouse.sql import identifier, literal

    if path.exists():
        raise FileExistsError("Use a new --snapshot path to retain earlier evidence")
    bundle = policy_bundle()
    validate_policy(bundle)
    p = bundle["policy"]
    environment()
    cfg = {**settings(), "role": "AQ_LOADER", "query_tag": "air-quality:S17"}
    schema = f"{identifier(cfg['database'])}.SILVER"
    ids = ",".join(str(int(x)) for x in p["sensor_ids"])
    start, end = literal(p["start_utc"]), literal(p["end_utc"])
    pa_filter = f"cohort='campaign_3min' AND sensor_id IN ({ids})"
    # One statement = one committed view of all tables and the refresh ledger.
    queries = {
        "pa_hours": f"SELECT * FROM {schema}.PA_HOURLY WHERE {pa_filter}",
        "pa_reports": (
            "SELECT sensor_id,report_ts_utc,source_record_id,latitude,longitude,"
            "is_usable,row_hash,method_version "
            f"FROM {schema}.PA_REPORT WHERE {pa_filter}"
        ),
        "airnow_hours": (
            f"SELECT * FROM {schema}.AIRNOW_HOURLY WHERE pollutant='PM25' "
            f"AND observed_hour_utc >= {start}::TIMESTAMP_NTZ "
            f"AND observed_hour_utc < {end}::TIMESTAMP_NTZ"
        ),
        "ledger": f"SELECT * FROM {schema}.PROCESSED_BATCH",
    }
    query = "\nUNION ALL\n".join(
        f"SELECT '{key}' AS source,OBJECT_CONSTRUCT_KEEP_NULL(t.*) AS payload "
        f"FROM ({value}) t"
        for key, value in queries.items()
    )
    query += (
        "\nUNION ALL SELECT 'metadata',OBJECT_CONSTRUCT("
        "'statement_at_utc',CURRENT_TIMESTAMP()::TIMESTAMP_NTZ::VARCHAR)"
    )
    tables = {key: [] for key in queries}
    with connect(cfg) as conn, conn.cursor() as cur:
        cur.execute(query)
        for key, value in cur:
            row = {k.lower(): v for k, v in json.loads(value).items()}
            if key == "metadata":
                bundle.update(row)
            else:
                tables[key].append(row)
        bundle.update(snowflake_query_id=cur.sfqid, extraction_sql=query)
    for values in tables.values():
        values.sort(key=lambda r: encoded(r))
    bundle.update(format_version=1, tables=tables)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = gzip.compress(encoded(bundle), mtime=0)
    with path.open("xb") as handle:
        handle.write(data)
    path.with_suffix(path.suffix + ".sha256").write_text(sha(data) + "\n")


def load_snapshot(path):
    data = path.read_bytes()
    if sha(data) != path.with_suffix(path.suffix + ".sha256").read_text().strip():
        raise ValueError("Snapshot checksum mismatch")
    bundle = json.loads(gzip.decompress(data))
    if bundle["format_version"] != 1:
        raise ValueError("Unsupported snapshot version")
    validate_policy(bundle)
    return bundle, sha(data)


def matches(bundle):
    """Only pre-campaign metadata enters the spatial assignment."""
    p = bundle["policy"]
    refs = [
        r
        for r in bundle["references"]
        if r["in_study_counties"]
        and r["valid_pm25_hours"] >= p["reference_minimum_baseline_hours"]
        and position(r)
    ]
    sensors = {s["sensor_id"]: s for s in bundle["sensors"]}
    result = []
    for sensor_id in sorted(p["sensor_ids"]):
        s = sensors.get(sensor_id, {})
        row = {
            "sensor_id": sensor_id,
            "latitude": s.get("latitude"),
            "longitude": s.get("longitude"),
            "site_id": None,
            "site_name": None,
            "distance_km": None,
            "stratum": "unmatched",
            "match_status": "missing_sensor_coordinate",
            "collocation_verified": False,
        }
        if position(s) and refs:
            d, _, ref = min(
                (distance(position(s), position(r)), r["site_id"], r) for r in refs
            )
            row.update(
                nearest_site_id=ref["site_id"],
                distance_km=d,
                site_name=ref["site_name"],
                reference_latitude=ref["latitude"],
                reference_longitude=ref["longitude"],
            )
            if d <= p["exploratory_km"]:
                row.update(
                    site_id=ref["site_id"],
                    match_status="matched",
                    stratum="primary" if d <= p["primary_km"] else "exploratory",
                )
            else:
                row["match_status"] = "outside_distance_limit"
        elif position(s):
            row["match_status"] = "no_eligible_reference"
        result.append(row)
    return result


def unique_index(rows, keys):
    index = {}
    for row in rows:
        key = tuple(row[k] for k in keys)
        if key in index:
            raise ValueError(f"Duplicate source key {key}")
        index[key] = row
    return index


def split_for(value, policy):
    t = utc(value)
    if not utc(policy["start_utc"]) <= t < utc(policy["end_utc"]):
        raise ValueError("Hour outside campaign")
    return "train" if t < utc(policy["holdout_start_utc"]) else "holdout"


def paired_hours(bundle, spatial):
    p, tables = bundle["policy"], bundle["tables"]
    pa = [
        dict(r, observed_hour_utc=hour(r["observed_hour_utc"]))
        for r in tables["pa_hours"]
    ]
    air = [
        dict(r, observed_hour_utc=hour(r["observed_hour_utc"]))
        for r in tables["airnow_hours"]
    ]
    unique_index(pa, ("sensor_id", "observed_hour_utc"))
    air_index = unique_index(air, ("airnow_site_id", "observed_hour_utc"))
    reports = unique_index(tables["pa_reports"], ("source_record_id",))
    mapping = {r["sensor_id"]: r for r in spatial}
    audit, paired = [], []
    for h in sorted(pa, key=lambda r: (r["observed_hour_utc"], r["sensor_id"])):
        if h["sensor_id"] not in mapping:
            raise ValueError("Unexpected sensor outside frozen cohort")
        m = mapping[h["sensor_id"]]
        a = air_index.get((m["site_id"], h["observed_hour_utc"]))
        row = {
            "sensor_id": h["sensor_id"],
            "hour_utc": h["observed_hour_utc"],
            "split": split_for(h["observed_hour_utc"], p),
            "site_id": m["site_id"],
            "site_name": m["site_name"],
            "stratum": m["stratum"],
            "distance_km": m["distance_km"],
            "pa_row_hash": h["row_hash"],
            "status": "paired",
        }
        if m["match_status"] != "matched":
            row["status"] = m["match_status"]
        elif not h["window_closed"]:
            row["status"] = "pa_open_hour"
        elif not h["is_eligible"]:
            row["status"] = "pa_ineligible"
        else:
            contributing = [reports.get((key,)) for key in h["source_record_ids"]]
            if (
                len(contributing) != h["valid_report_count"]
                or not contributing
                or len(set(h["source_record_ids"])) != len(contributing)
            ):
                raise ValueError("Hourly contributor count does not reconcile")
            baseline = (m["latitude"], m["longitude"])
            for r in contributing:
                if (
                    not r
                    or not r["is_usable"]
                    or r["sensor_id"] != h["sensor_id"]
                    or utc(r["report_ts_utc"]).replace(
                        minute=0, second=0, microsecond=0
                    )
                    != utc(h["observed_hour_utc"])
                ):
                    raise ValueError("Hourly lineage does not reconcile")
            if any(not position(r) for r in contributing):
                row["status"] = "pa_missing_coordinate"
            elif any(
                distance(position(r), baseline) > p["maximum_coordinate_drift_km"]
                for r in contributing
            ):
                row["status"] = "pa_coordinate_drift"
            elif a is None:
                row["status"] = "airnow_missing_hour"
            elif (
                not a["concentration_usable"]
                or a["is_withdrawn"]
                or a["observation_status"] != "present"
            ):
                row["status"] = "airnow_" + a["observation_status"]
                if row["status"] == "airnow_present":
                    row["status"] = "airnow_unusable_concentration"
            elif (
                not a["is_in_study_area"]
                or a["country_code"] != "US"
                or a["unit_standard"] != "ug/m3"
                or a["pollutant"] != "PM25"
            ):
                row["status"] = "airnow_invalid_scope_or_unit"
            elif not position(a):
                row["status"] = "airnow_missing_coordinate"
            elif (
                distance(
                    position(a), (m["reference_latitude"], m["reference_longitude"])
                )
                > p["maximum_coordinate_drift_km"]
            ):
                row["status"] = "airnow_coordinate_drift"
            else:
                current_max = max(
                    distance(position(r), position(a)) for r in contributing
                )
                limit = (
                    p["primary_km"]
                    if m["stratum"] == "primary"
                    else p["exploratory_km"]
                )
                row["actual_max_distance_km"] = current_max
                if current_max > limit:
                    row["status"] = "hour_outside_fixed_distance_stratum"
        if row["status"] == "paired":
            values = (
                h["pm25_cf1_mean"],
                h["pm25_corrected"],
                a["concentration_standard"],
            )
            if not all(
                isinstance(v, (int, float)) and math.isfinite(v) for v in values
            ):
                raise ValueError("Eligible measurements must be finite")
            if values[0] < 0 or values[2] < 0:
                raise ValueError("Negative input escaped Silver eligibility")
            row.update(
                raw=values[0],
                corrected=values[1],
                reference=values[2],
                humidity=h["humidity_mean"],
                valid_report_count=h["valid_report_count"],
                airnow_row_hash=a["row_hash"],
                airnow_snapshot_id=a["source_snapshot_id"],
                airnow_record_id=a["source_record_id"],
                airnow_retrieved_at_utc=a["source_retrieved_at_utc"],
                pa_method_version=h["method_version"],
                airnow_method_version=a["method_version"],
            )
            paired.append(row.copy())
        audit.append(row)
    return paired, audit


def reference_hours(pairs):
    grouped = defaultdict(list)
    for row in pairs:
        grouped[row["stratum"], row["site_id"], row["hour_utc"]].append(row)
    result = []
    for (stratum, site, t), group in sorted(grouped.items()):
        if len({r["split"] for r in group}) != 1:
            raise ValueError("Reference hour crosses the train/holdout boundary")
        if len({r["reference"] for r in group}) != 1:
            raise ValueError("Conflicting reference concentration")
        result.append(
            {
                "stratum": stratum,
                "site_id": site,
                "hour_utc": t,
                "split": group[0]["split"],
                "reference": group[0]["reference"],
                "raw": fmean(r["raw"] for r in group),
                "corrected": fmean(r["corrected"] for r in group),
                "sensor_count": len(group),
            }
        )
    return result


def metric(rows):
    if not rows:
        return {
            "n": 0,
            "sites": 0,
            "hours": 0,
            "days": 0,
            "raw_bias": None,
            "corrected_bias": None,
            "raw_mae": None,
            "corrected_mae": None,
            "raw_rmse": None,
            "corrected_rmse": None,
            "mae_reduction": None,
            "mae_reduction_percent": None,
        }
    result = {
        "n": len(rows),
        "sites": len({r["site_id"] for r in rows}),
        "hours": len({r["hour_utc"] for r in rows}),
        "days": len({utc(r["hour_utc"]).date() for r in rows}),
        "first_hour": min(r["hour_utc"] for r in rows),
        "last_hour": max(r["hour_utc"] for r in rows),
    }
    for label in ("raw", "corrected"):
        errors = [r[label] - r["reference"] for r in rows]
        result[label + "_bias"] = fmean(errors)
        result[label + "_mae"] = fmean(abs(v) for v in errors)
        result[label + "_rmse"] = math.sqrt(fmean(v * v for v in errors))
    result["mae_reduction"] = result["raw_mae"] - result["corrected_mae"]
    result["mae_reduction_percent"] = (
        100 * result["mae_reduction"] / result["raw_mae"] if result["raw_mae"] else None
    )
    return result


def evaluate(bundle):
    validate_policy(bundle)
    spatial = matches(bundle)
    pairs, audit = paired_hours(bundle, spatial)
    aggregated = reference_hours(pairs)
    metrics = []
    for grain, values in (("sensor_hour", pairs), ("reference_hour", aggregated)):
        for split in ("train", "holdout"):
            for stratum in ("primary", "exploratory"):
                subset = [
                    r for r in values if r["split"] == split and r["stratum"] == stratum
                ]
                metrics.append(
                    {
                        "grain": grain,
                        "split": split,
                        "stratum": stratum,
                        **metric(subset),
                    }
                )
    per_sensor = []
    for m in spatial:
        subset = [
            r
            for r in pairs
            if r["sensor_id"] == m["sensor_id"] and r["split"] == "holdout"
        ]
        per_sensor.append(
            {
                "sensor_id": m["sensor_id"],
                "site_id": m["site_id"],
                "stratum": m["stratum"],
                **metric(subset),
            }
        )
    return {
        "matches": spatial,
        "pairs": pairs,
        "reference_hours": aggregated,
        "audit": audit,
        "metrics": metrics,
        "per_sensor": per_sensor,
        "funnel": dict(sorted(Counter(r["status"] for r in audit).items())),
    }


def csv_write(path, rows):
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def run(snapshot, output, report):
    from analysis.calibration_report import plots, write_report

    bundle, digest = load_snapshot(snapshot)
    result = evaluate(bundle)
    output.mkdir(parents=True, exist_ok=True)
    for name in ("matches", "pairs", "reference_hours", "audit", "per_sensor"):
        csv_write(output / f"{name}.csv", result[name])
    summary = {
        "snapshot_sha256": digest,
        "statement_at_utc": bundle["statement_at_utc"],
        "snowflake_query_id": bundle["snowflake_query_id"],
        "policy": bundle["policy"],
        "funnel": result["funnel"],
        "metrics": result["metrics"],
        "source_counts": {k: len(v) for k, v in bundle["tables"].items()},
        "code_sha256": {
            p: sha((ROOT / p).read_bytes())
            for p in ("analysis/calibration.py", "analysis/calibration_report.py")
        },
    }
    (output / "metrics.json").write_bytes(encoded(summary))
    plots(result, output, bundle["policy"])
    write_report(bundle, summary, result, snapshot, output, report)
    print(
        json.dumps(
            {
                "report": str(report),
                "funnel": result["funnel"],
                "holdout_reference_metrics": [
                    m
                    for m in result["metrics"]
                    if m["split"] == "holdout" and m["grain"] == "reference_hour"
                ],
            }
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT)
    parser.add_argument("--extract", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--report", type=Path, default=ROOT / "docs/calibration_report.md"
    )
    args = parser.parse_args()
    if args.extract:
        extract(args.snapshot)
    run(args.snapshot, args.output or args.snapshot.parent, args.report)


if __name__ == "__main__":
    main()
