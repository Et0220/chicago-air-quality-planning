"""Publish one immutable S19 release and the read-only S20 Snowflake contract."""

import argparse
import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

import sqlparse

from analysis.calibration import encoded, sha, utc
from analysis.scheduling import PRIMARY_SNAPSHOT, evaluate, read_snapshot
from analysis.venue_mapping import mappings
from warehouse.connection import connect, environment, settings
from warehouse.sql import ROOT, identifier

OUT = ROOT / "output/serving"
S18 = ROOT / "output/venues/source_snapshot.json"
FRESHNESS_MINUTES = 120
SCHEMA = "SERVING"
ROLE = "APP_READER"
VIEWS = (
    "VENUE_WINDOW_SUMMARY",
    "VENUE_SEASON_DISTRIBUTION",
    "PAIRED_WINDOW_DIFF",
    "EPISODES",
    "LIVE_SENSOR_LATEST",
    "AIRNOW_LATEST",
    "COVERAGE",
)


def ntz(value):
    return utc(value).replace(tzinfo=None).isoformat(sep=" ")


def prepare(snapshot=PRIMARY_SNAPSHOT):
    data, digest = read_snapshot(snapshot)
    stats = evaluate(data)
    raw = S18.read_bytes()
    if sha(raw) != data["s18_snapshot_sha256"]:
        raise ValueError("S19 and the pinned S18 coverage snapshot differ")
    original = json.loads(raw)
    # A release captures both the observed sample and its analytical definition.
    content_hash = sha(encoded({"snapshot_sha256": digest, "results": stats}))
    cohort = {key: g for g in stats["monitor_groups"] for key in g["venue_keys"]}
    matches = defaultdict(dict)
    for row in mappings(original):
        matches[row["venue_key"]][row["source"]] = row
    venues = []
    for row in original["venues"]:
        key = row["venue_key"]
        epa, air, pa = (matches[key][s] for s in ("epa", "airnow", "purpleair"))
        group = cohort.get(key)
        venues.append(
            dict(
                release_id=content_hash,
                venue_key=key,
                venue_name=row["venue_name"],
                activity_point=row["activity_point"],
                latitude=row["latitude"],
                longitude=row["longitude"],
                historical_status=epa["status"],
                epa_monitor_key=epa["assigned_id"],
                epa_distance_km=epa["distance_km"] if epa["assigned_id"] else None,
                nearest_epa_monitor_key=epa["nearest_id"],
                nearest_epa_distance_km=epa["distance_km"],
                independent_paired_days=epa.get("paired_dates")
                if epa["assigned_id"]
                else None,
                first_paired_date=epa.get("first_paired_date")
                if epa["assigned_id"]
                else None,
                last_paired_date=epa.get("last_paired_date")
                if epa["assigned_id"]
                else None,
                series_representative=group["representative"] if group else None,
                venues_on_series=len(group["venue_keys"]) if group else None,
                airnow_status=air["status"],
                airnow_site_id=air["assigned_id"],
                airnow_distance_km=air["distance_km"] if air["assigned_id"] else None,
                purpleair_status=pa["status"],
                purpleair_sensor_id=int(pa["assigned_id"])
                if pa["assigned_id"]
                else None,
                purpleair_distance_km=pa["distance_km"] if pa["assigned_id"] else None,
            )
        )
    coverage, policy = stats["coverage"], data["policy"]
    morning, afternoon = policy["windows"]["morning"], policy["windows"]["afternoon"]
    release = dict(
        release_id=content_hash,
        s19_query_id=data["query_id"],
        s19_snapshot_at_utc=ntz(data["snapshot_utc"]),
        s18_sha256=data["s18_snapshot_sha256"],
        shared_days=coverage["shared_days"],
        first_shared_date=coverage["first_date"],
        last_shared_date=coverage["last_date"],
        elevated_threshold_ug_m3=policy["elevated_pm25_ug_m3"],
        morning_start=f"{morning[0]:02}:00:00",
        morning_end=f"{morning[1]:02}:00:00",
        afternoon_start=f"{afternoon[0]:02}:00:00",
        afternoon_end=f"{afternoon[1]:02}:00:00",
        local_timezone=policy["timezone"],
    )
    days = [dict(r, release_id=content_hash) for r in stats["daily"]]
    episodes = [
        dict(
            r,
            release_id=content_hash,
            start_utc=ntz(r["start_utc"]),
            end_exclusive_utc=ntz(r["end_exclusive_utc"]),
        )
        for r in stats["episodes"]
    ]
    return {
        "release": release,
        "venues": venues,
        "days": days,
        "episodes": episodes,
        "stats": stats,
        "snapshot_sha256": digest,
    }


def context(db):
    return {
        **settings(),
        "database": db,
        "schema": SCHEMA,
        "role": ROLE,
        "query_tag": "air-quality:S20",
    }


def insert(cur, table, rows):
    if not rows:
        return
    cols = tuple(rows[0])
    query = (
        f"INSERT INTO {table} ({', '.join(identifier(c) for c in cols)}) "
        f"VALUES ({','.join(['%s'] * len(cols))})"
    )
    for start in range(0, len(rows), 250):
        cur.executemany(
            query, [tuple(r[c] for c in cols) for r in rows[start : start + 250]]
        )


def deploy(cfg, bundle):
    from warehouse.check_serving import verify_historical

    db, wh = cfg["database"], cfg["warehouse"]
    release = bundle["release"]
    with connect(cfg, bootstrap=True) as conn, conn.cursor() as cur:
        cur.execute(f"USE WAREHOUSE {wh}")
        cur.execute("USE SECONDARY ROLES NONE")
        for name in ("storage", "historical", "live"):
            path = ROOT / f"snowflake/views/serving_{name}.sql"
            sql = path.read_text().format(db=db, freshness_minutes=FRESHNESS_MINUTES)
            for stmt in sqlparse.split(sql):
                cur.execute(stmt)
        backing = f"{db}.SERVING_DATA"
        tables = {
            "S19_VENUE": bundle["venues"],
            "S19_DAY": bundle["days"],
            "S19_EPISODE": bundle["episodes"],
        }
        cur.execute("BEGIN")
        try:
            existing = cur.execute(
                f"SELECT COUNT(*) FROM {backing}.S19_RELEASE WHERE release_id=%s",
                (release["release_id"],),
            ).fetchone()[0]
            if existing not in (0, 1):
                raise ValueError("Duplicate publication metadata")
            if not existing:
                for table, content in tables.items():
                    insert(cur, f"{backing}.{table}", content)
                insert(
                    cur,
                    f"{backing}.S19_RELEASE",
                    [
                        dict(
                            release, published_at_utc=ntz(datetime.now(UTC).isoformat())
                        )
                    ],
                )
            for table, content in tables.items():
                count = cur.execute(
                    f"SELECT COUNT(*) FROM {backing}.{table} WHERE release_id=%s",
                    (release["release_id"],),
                ).fetchone()[0]
                if count != len(content):
                    raise ValueError(
                        f"Loaded {table} row count differs from the snapshot"
                    )
            historical = verify_historical(cur, cfg, bundle)
            cur.execute("COMMIT")
            commit_query = cur.sfqid
        except BaseException:
            cur.execute("ROLLBACK")
            raise

        cur.execute(
            f"CREATE ROLE IF NOT EXISTS {ROLE} COMMENT='S20 serving view reader'"
        )
        for obj in (f"WAREHOUSE {wh}", f"DATABASE {db}", f"SCHEMA {db}.{SCHEMA}"):
            cur.execute(f"GRANT USAGE ON {obj} TO ROLE {ROLE}")
        for view in VIEWS:
            cur.execute(f"GRANT SELECT ON VIEW {db}.{SCHEMA}.{view} TO ROLE {ROLE}")
        current_user = cur.execute("SELECT CURRENT_USER()").fetchone()[0]
        cur.execute(
            f"GRANT ROLE {ROLE} TO USER IDENTIFIER(%s)",
            ('"' + current_user.replace('"', '""') + '"',),
        )
    return {
        "status": "unchanged" if existing else "published",
        "commit_query_id": commit_query,
        "release_id": release["release_id"],
        "snapshot_sha256": bundle["snapshot_sha256"],
        "backing_row_counts": {t: len(rows) for t, rows in tables.items()},
        "historical_validation": historical,
    }


def main():
    from warehouse.check_serving import check

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deploy", action="store_true")
    parser.add_argument("--snapshot", type=Path, default=PRIMARY_SNAPSHOT)
    args = parser.parse_args()
    environment()
    cfg = context(settings()["database"])
    bundle = prepare(args.snapshot)
    OUT.mkdir(parents=True, exist_ok=True)
    if args.deploy:
        result = deploy(cfg, bundle)
        name = "replay.json" if result["status"] == "unchanged" else "deployment.json"
        (OUT / name).write_bytes(encoded(result))
        print(json.dumps(result))
    result = check(cfg, bundle)
    (OUT / "verification.json").write_bytes(encoded(result))
    print(
        json.dumps({"status": result["status"], "max_seconds": result["max_seconds"]})
    )
    if result["status"] != "verified":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
