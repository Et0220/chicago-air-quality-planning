"""Freeze S18 source coverage and map approved venue points to each source."""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

import yaml

from analysis.calibration import csv_write, distance, encoded, position, sha, utc
from warehouse.connection import connect, environment, settings
from warehouse.scd import event
from warehouse.sql import ROOT

OUTPUT = ROOT / "output/venues"
SOURCES = ("epa", "airnow", "purpleair")


def inputs():
    path = ROOT / "analysis/venues.csv"
    with path.open(newline="") as handle:
        venues = list(csv.DictReader(handle))
    if not 8 <= len(venues) <= 15 or len({r["venue_key"] for r in venues}) != len(
        venues
    ):
        raise ValueError("Expected 8–15 venues with unique keys")
    for row in venues:
        row["latitude"] = float(row["latitude"])
        row["longitude"] = float(row["longitude"])
        if not position(row):
            raise ValueError(f"Invalid coordinates: {row['venue_key']}")
    policy = yaml.safe_load((ROOT / "config/venues.yaml").read_text())
    return {"policy": policy, "venues": venues, "venues_sha256": sha(path.read_bytes())}


def sql_config(config, policy):
    time = policy["windows"]
    for window in time.values():
        if len(window) != 2 or not 0 <= window[0] < window[1] <= 24:
            raise ValueError("Invalid local hour interval")
    if time["morning"][1] > time["afternoon"][0]:
        raise ValueError("Session windows must be disjoint")
    if policy["timezone"] != "America/Chicago":
        raise ValueError("EPA source facts already use America/Chicago")
    if policy["historical_parameter_code"] != "88101":
        raise ValueError("This history policy requires 88101 PM2.5")
    return dict(
        analytics=f"{config['database']}.{config['schema']}",
        silver=f"{config['database']}.SILVER",
        historical_parameter_code=policy["historical_parameter_code"],
        morning_start=int(time["morning"][0]),
        morning_end=int(time["morning"][1]),
        afternoon_start=int(time["afternoon"][0]),
        afternoon_end=int(time["afternoon"][1]),
        minimum_hours_per_window=int(policy["minimum_hours_per_window"]),
        live_lookback_hours=int(policy["live_lookback_hours"]),
    )


def capture(path):
    if path.exists():
        raise FileExistsError("Choose a new snapshot path for a later extraction")
    data = inputs()
    environment()
    cfg = {**settings(), "role": "AQ_LOADER", "query_tag": "air-quality:S18:coverage"}
    query = (
        (ROOT / "analysis/venue_sources.sql")
        .read_text()
        .format(**sql_config(cfg, data["policy"]))
    )
    data.update(extraction_sql=query, tables={})
    with connect(cfg) as conn, conn.cursor() as cur:
        cur.execute(query)
        for source, payload in cur:
            row = {k.lower(): v for k, v in json.loads(payload).items()}
            if source == "metadata":
                data.update(row)
            else:
                data["tables"].setdefault(source, []).append(row)
        data["query_id"] = cur.sfqid
    for table in data["tables"].values():
        table.sort(key=encoded)
    if not data["tables"].get("warehouse_commit") or "snapshot_utc" not in data:
        raise ValueError("Expected warehouse commit and snapshot evidence")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(encoded(data))


def nearest(venue, source, candidates, policy):
    eligible = [
        row
        for row in candidates
        if position(row)
        and (source != "epa" or row["paired_dates"] >= policy["minimum_paired_dates"])
    ]
    row = {
        "venue_key": venue["venue_key"],
        "venue_name": venue["venue_name"],
        "source": source,
        "status": "no_eligible_source",
        "assigned_id": None,
        "nearest_id": None,
        "distance_km": None,
    }
    if not eligible:
        return row
    loc = position(venue)
    candidate = min(
        eligible,
        key=lambda item: (
            distance(loc, position(item)),
            item["source_id"],
            *position(item),
        ),
    )
    km = distance(loc, position(candidate))
    status = "coverage_gap_distance"
    if km <= policy["primary_distance_km"]:
        status = "primary"
    elif km <= policy["maximum_distance_km"]:
        status = "exploratory"
    row.update(
        **candidate, nearest_id=candidate["source_id"], distance_km=km, status=status
    )
    if status in ("primary", "exploratory"):
        row["assigned_id"] = candidate["source_id"]
    return row


def mappings(data):
    policy = data["policy"]
    if not 0 < policy["primary_distance_km"] < policy["maximum_distance_km"]:
        raise ValueError("Invalid venue distance bands")
    return [
        nearest(venue, source, data["tables"].get(source, []), policy)
        for venue in data["venues"]
        for source in SOURCES
    ]


def dimension_events(data, mapping):
    policy = data["policy"]
    for venue in data["venues"]:
        selected = {
            r["source"]: r for r in mapping if r["venue_key"] == venue["venue_key"]
        }
        history = selected["epa"]
        attrs = dict(
            venue,
            monitor_key=history["assigned_id"],
            distance_km=history["distance_km"] if history["assigned_id"] else None,
            policy=policy,
        )
        fields = ("status", "assigned_id", "distance_km", "latitude", "longitude")
        attrs["coverage"] = {
            source: {field: row.get(field) for field in fields}
            for source, row in selected.items()
        }
        yield event(
            "venue",
            venue["venue_key"],
            utc(data["snapshot_utc"]).isoformat(),
            attrs,
            venue["source_uri"],
            venue["source_sha256"],
            "S18 planning assignment observed at frozen coverage snapshot; "
            "no retrospective venue validity",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--snapshot", type=Path, default=OUTPUT / "source_snapshot.json"
    )
    parser.add_argument("--extract", action="store_true")
    parser.add_argument("--load", action="store_true")
    args = parser.parse_args()
    if args.extract:
        capture(args.snapshot)
    raw = args.snapshot.read_bytes()
    data = json.loads(raw)
    output = args.snapshot.parent
    mapping = mappings(data)
    events = list(dimension_events(data, mapping))
    csv_write(output / "venue_monitor_mapping.csv", mapping)
    (output / "dimension_events.json").write_bytes(encoded(events))
    result = {
        "snapshot_utc": data["snapshot_utc"],
        "source_query_id": data["query_id"],
        "snapshot_sha256": sha(raw),
        "venues": len(data["venues"]),
        "source_status": {
            s: dict(Counter(r["status"] for r in mapping if r["source"] == s))
            for s in SOURCES
        },
    }
    if args.load:
        from warehouse.venues import load

        result["warehouse"] = load(events)
        name = (
            "warehouse_replay.json"
            if result["warehouse"]["status"] == "unchanged"
            else "warehouse_verification.json"
        )
        (output / name).write_bytes(encoded(result))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
