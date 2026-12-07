"""S19 paired scheduling comparisons against the frozen S18 venue mapping."""

import argparse
import gzip
import json
import math
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from itertools import combinations
from pathlib import Path
from statistics import fmean, quantiles
from zoneinfo import ZoneInfo

from analysis.calibration import csv_write, encoded, sha, utc
from warehouse.connection import connect, environment, settings
from warehouse.sql import ROOT, identifier, literal

OUT = ROOT / "output/scheduling"
S18 = ROOT / "output/venues/source_snapshot.json"
PAIR_SNAPSHOT = OUT / "snapshot.json.gz"
PRIMARY_SNAPSHOT = OUT / "primary" / "snapshot.json.gz"
PRIMARY_REPORT = ROOT / "docs/analysis_findings.md"
PAIR_REPORT = ROOT / "docs/analysis_findings_portage_humboldt.md"
SEASONS = ("Winter", "Spring", "Summer", "Fall")
WINDOWS = ("morning", "afternoon")
HOUR = timedelta(hours=1)


def capture(path, keys=None):
    from analysis.venue_mapping import mappings

    if path.exists():
        raise FileExistsError("Choose a new snapshot path for a new extraction")
    raw = S18.read_bytes()
    s18 = json.loads(raw)
    policy = s18["policy"]
    epa = {r["venue_key"]: r for r in mappings(s18) if r["source"] == "epa"}
    if keys is None:
        keys = [key for key, row in epa.items() if row["status"] == "primary"]
    if len(keys) < 2 or len(set(keys)) != len(keys):
        raise ValueError("Choose at least two distinct venues")
    venues = [epa[key] for key in keys]
    if any(not r["assigned_id"] for r in venues):
        raise ValueError("Every venue needs supported historical coverage")
    assignments = ",\n        ".join(
        "("
        + ", ".join(
            (
                literal(r["venue_key"]),
                literal(r["assigned_id"]),
                str(float(r["latitude"])),
                str(float(r["longitude"])),
            )
        )
        + ")"
        for r in venues
    )
    environment()
    cfg = {
        **settings(),
        "schema": "ANALYTICS",
        "role": "AQ_LOADER",
        "query_tag": "air-quality:S19",
    }
    morning, afternoon = (policy["windows"][key] for key in WINDOWS)
    query = (
        (ROOT / "analysis/scheduling_sources.sql")
        .read_text()
        .format(
            assignments=assignments,
            schema=f"{identifier(cfg['database'])}.ANALYTICS",
            morning_start=int(morning[0]),
            morning_end=int(morning[1]),
            afternoon_start=int(afternoon[0]),
            afternoon_end=int(afternoon[1]),
            parameter=int(policy["historical_parameter_code"]),
            minimum_hours=int(policy["minimum_hours_per_window"]),
        )
    )
    tables = defaultdict(list)
    data = {
        "format_version": 1,
        "s18_snapshot_sha256": sha(raw),
        "s18_snapshot_query_id": s18["query_id"],
        "policy": policy,
        "venues": venues,
        "extraction_sql": query,
        "tables": tables,
    }
    with connect(cfg) as conn, conn.cursor() as cur:
        cur.execute(query)
        for source, payload in cur:
            row = {k.lower(): v for k, v in json.loads(payload).items()}
            if source == "metadata":
                data.update(row)
            else:
                tables[source].append(row)
        data["query_id"] = cur.sfqid
    commit_fields = ("year", "s12_batch", "commit_generation", "commit_sha256")

    def commit_ids(rows):
        return {tuple(r[k] for k in commit_fields) for r in rows}

    if commit_ids(tables["warehouse_commit"]) != commit_ids(
        s18["tables"]["warehouse_commit"]
    ):
        raise ValueError(
            "Archive commits changed since S18. Refresh S18 coverage first."
        )
    commits = {
        r["year"]: (r["s12_batch"], r["commit_generation"])
        for r in tables["warehouse_commit"]
    }
    if any(
        commits[r["year"]] != (r["s12_batch"], r["commit_generation"])
        for r in tables["hourly"]
    ):
        raise ValueError("Fact lineage disagrees with the retained archive commits")
    for values in tables.values():
        values.sort(key=encoded)
    if not tables["hourly"] or not tables["daily"]:
        raise ValueError("Expected hourly observations and shared dates")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = gzip.compress(encoded(data), mtime=0)
    with path.open("xb") as handle:
        handle.write(payload)
    path.with_suffix(path.suffix + ".sha256").write_text(sha(payload) + "\n")


def read_snapshot(path):
    payload = path.read_bytes()
    digest = sha(payload)
    if digest != path.with_suffix(path.suffix + ".sha256").read_text().strip():
        raise ValueError("Scheduling snapshot checksum mismatch")
    data = json.loads(gzip.decompress(payload))
    if data["format_version"] != 1:
        raise ValueError("Unsupported scheduling snapshot")
    return data, digest


def group_hours(hourly, policy):
    timezone = ZoneInfo(policy["timezone"])
    by_venue = defaultdict(dict)
    for row in hourly:
        timestamp = utc(row["observed_hour_utc"])
        local = timestamp.astimezone(timezone)
        value = row["pm25"]
        if (
            timestamp.minute
            or timestamp.second
            or timestamp.microsecond
            or local.date().isoformat() != row["local_date"]
            or local.hour != row["local_hour"]
            or not math.isfinite(value)
            or value < 0
        ):
            raise ValueError("Invalid observation or inconsistent local hour")
        expected_window = next(
            (
                key
                for key, (start, stop) in policy["windows"].items()
                if start <= local.hour < stop
            ),
            None,
        )
        if row["session_window"] != expected_window:
            raise ValueError("Window does not match the Chicago clock")
        series = by_venue[row["venue_key"]]
        if timestamp in series:
            raise ValueError("Duplicate venue UTC hour")
        series[timestamp] = row
    return by_venue


def local_labels(day):
    d = date.fromisoformat(day)
    return SEASONS[(d.month % 12) // 3], "Weekend" if d.weekday() >= 5 else "Weekday"


def date_windows(series, times):
    groups = defaultdict(list)
    for t in sorted(times):
        row = series[t]
        key = row["session_window"]
        if key is not None:
            groups[row["local_date"], key].append(row["pm25"])
    return groups


def eligible_dates(groups, minimum):
    return {
        day
        for day, _ in groups
        if all(len(groups.get((day, w), ())) >= minimum for w in WINDOWS)
    }


def pair_dates(by_venue, keys, policy):
    minimum = policy["minimum_hours_per_window"]
    intersection = set.intersection(*(set(by_venue[key]) for key in keys))
    overlap_groups = {key: date_windows(by_venue[key], intersection) for key in keys}
    days = eligible_dates(overlap_groups[keys[0]], minimum)
    eligible = {
        key: eligible_dates(date_windows(by_venue[key], by_venue[key]), minimum)
        for key in keys
    }
    if not days <= set.intersection(*eligible.values()):
        raise ValueError("Shared dates must qualify at every venue")
    rows = []
    threshold = policy["elevated_pm25_ug_m3"]
    for day in sorted(days):
        season, day_type = local_labels(day)
        for key in keys:
            row = {
                "venue_key": key,
                "local_date": day,
                "season": season,
                "day_type": day_type,
            }
            for w in WINDOWS:
                values = overlap_groups[key][day, w]
                row[w + "_n"] = len(values)
                row[w + "_mean"] = fmean(values)
                row[w + "_elevated_hours"] = sum(x > threshold for x in values)
            row["afternoon_minus_morning"] = row["afternoon_mean"] - row["morning_mean"]
            rows.append(row)
    return rows, eligible


def verify_daily(rows, sql_daily):
    expected = {}
    for r in rows:
        for w in WINDOWS:
            expected[r["venue_key"], r["local_date"], w] = (r[w + "_n"], r[w + "_mean"])
    received = set()
    for r in sql_daily:
        key = r["venue_key"], r["local_date"], r["session_window"]
        if key in received or key not in expected:
            raise ValueError("Unexpected SQL venue, day or window")
        n, mean = expected[key]
        if n != r["n_hours"] or not math.isclose(
            mean, r["mean_pm25"], rel_tol=0, abs_tol=1e-9
        ):
            raise ValueError(f"SQL and Python paired windows disagree: {key}")
        received.add(key)
    if received != expected.keys():
        raise ValueError("SQL paired windows are incomplete")


def episodes(series, retained_dates, threshold):
    values = {
        t: row for t, row in series.items() if row["local_date"] in retained_dates
    }
    runs = []
    start = end = None
    for t, row in sorted(values.items()):
        if row["pm25"] <= threshold:
            continue
        if end is None or t - end != HOUR:
            runs.append((t, t))
        else:
            runs[-1] = (start, t)
        start, end = runs[-1]
    result = []
    for first, last in runs:
        duration = (last - first) // HOUR + 1
        result.append(
            {
                "start_utc": first.isoformat(),
                "end_exclusive_utc": (last + HOUR).isoformat(),
                "start_local_date": values[first]["local_date"],
                "observed_hours": duration,
                "peak_pm25": max(
                    values[first + i * HOUR]["pm25"] for i in range(duration)
                ),
                "start_adjacent_hour_missing": first - HOUR not in values,
                "end_adjacent_hour_missing": last + HOUR not in values,
            }
        )
    return result


def describe(values):
    cuts = quantiles(values, n=100, method="inclusive")
    p10, p25, median, p75, p90 = (cuts[p - 1] for p in (10, 25, 50, 75, 90))
    return dict(mean=fmean(values), p10=p10, p25=p25, median=median, p75=p75, p90=p90)


def summaries(daily, keys, series_keys):
    grid = defaultdict(dict)
    for row in daily:
        grid[row["local_date"]][row["venue_key"]] = row
    groups = defaultdict(list)
    for day, pair in sorted(grid.items()):
        season, day_type = local_labels(day)
        for label in (
            ("All", "All"),
            (season, "All"),
            ("All", day_type),
            (season, day_type),
        ):
            groups[label].append(pair)
    distributions, contrasts = [], []
    for (season, day_type), pairs in groups.items():
        attrs = {"season": season, "day_type": day_type, "days": len(pairs)}
        for key in keys:
            vals = [p[key] for p in pairs]
            for w in WINDOWS:
                hours = sum(r[w + "_n"] for r in vals)
                count = sum(r[w + "_elevated_hours"] for r in vals)
                distributions.append(
                    {
                        **attrs,
                        "venue_key": key,
                        "window": w,
                        "observation_hours": hours,
                        "elevated_hours": count,
                        "elevated_hour_fraction": count / hours,
                        **describe([r[w + "_mean"] for r in vals]),
                    }
                )
            contrasts.append(
                contrast(
                    attrs,
                    "afternoon_minus_morning",
                    key,
                    None,
                    [r["afternoon_minus_morning"] for r in vals],
                )
            )
        for a, b in combinations(series_keys, 2):
            for w in WINDOWS:
                contrasts.append(
                    contrast(
                        attrs,
                        w,
                        b,
                        a,
                        [p[b][w + "_mean"] - p[a][w + "_mean"] for p in pairs],
                    )
                )
            contrasts.append(
                contrast(
                    attrs,
                    "afternoon_shift_difference",
                    b,
                    a,
                    [
                        p[b]["afternoon_minus_morning"]
                        - p[a]["afternoon_minus_morning"]
                        for p in pairs
                    ],
                )
            )
    return distributions, contrasts


def contrast(attrs, comparison, left, right, values):
    return {
        **attrs,
        "comparison": comparison,
        "venue_key": left,
        "comparison_venue": right,
        **describe(values),
        "days_lower": sum(x < -1e-9 for x in values),
        "days_higher": sum(x > 1e-9 for x in values),
        "days_tied": sum(abs(x) <= 1e-9 for x in values),
    }


def monitor_groups(venues, by_venue):
    groups = {}
    for venue in venues:
        key = venue["venue_key"]
        identity = tuple(venue[k] for k in ("assigned_id", "latitude", "longitude"))
        group = groups.setdefault(
            identity,
            {
                "monitor_key": identity[0],
                "latitude": identity[1],
                "longitude": identity[2],
                "representative": key,
                "venue_keys": [],
            },
        )
        series = by_venue[key]
        if any(row["monitor_key"] != identity[0] for row in series.values()):
            raise ValueError(f"Unexpected monitor for {key}")
        if group["representative"] != key:
            first = by_venue[group["representative"]]
            if series.keys() != first.keys() or any(
                row["row_hash"] != first[t]["row_hash"]
                or row["pm25"] != first[t]["pm25"]
                for t, row in series.items()
            ):
                raise ValueError(f"Shared monitor data disagree for {key}")
        group["venue_keys"].append(key)
    return list(groups.values())


def evaluate(data):
    policy, venues = data["policy"], data["venues"]
    keys = [r["venue_key"] for r in venues]
    by_venue = group_hours(data["tables"]["hourly"], policy)
    if by_venue.keys() != set(keys):
        raise ValueError("Unexpected venue coverage")
    groups = monitor_groups(venues, by_venue)
    series_keys = [g["representative"] for g in groups]
    daily, eligible = pair_dates(by_venue, keys, policy)
    verify_daily(daily, data["tables"]["daily"])
    days = {r["local_date"] for r in daily}
    if not days:
        raise ValueError("No shared dates with usable hours in both windows")
    distributions, contrasts = summaries(daily, keys, series_keys)
    daily_complete = [
        r
        for r in daily
        if all(
            r[w + "_n"] == policy["windows"][w][1] - policy["windows"][w][0]
            for w in WINDOWS
        )
    ]
    _, complete_contrasts = summaries(daily_complete, keys, series_keys)
    all_runs, episode_counts = [], []
    threshold = policy["elevated_pm25_ug_m3"]
    tz = ZoneInfo(policy["timezone"])
    expected_hours = 0
    for label in days:
        d = date.fromisoformat(label)
        start, stop = (date_at_midnight(day, tz) for day in (d, d + timedelta(days=1)))
        expected_hours += (stop - start) // HOUR
    for key in series_keys:
        series = by_venue[key]
        runs = episodes(series, days, threshold)
        all_runs.extend(dict(r, venue_key=key) for r in runs)
        durations = [r["observed_hours"] for r in runs]
        episode_counts.append(
            {
                "venue_key": key,
                "episodes": len(runs),
                "elevated_hours": sum(durations),
                "longest_observed_hours": max(durations, default=0),
                "episodes_adjacent_to_missing": sum(
                    r["start_adjacent_hour_missing"] or r["end_adjacent_hour_missing"]
                    for r in runs
                ),
                "observed_hours": sum(r["local_date"] in days for r in series.values()),
                "expected_hours": expected_hours,
            }
        )
    independent_overlap = len(set.intersection(*eligible.values()))
    return {
        "daily": daily,
        "distributions": distributions,
        "contrasts": contrasts,
        "complete_contrasts": complete_contrasts,
        "episodes": all_runs,
        "episode_summary": episode_counts,
        "monitor_groups": groups,
        "coverage": {
            "shared_days": len(days),
            "first_date": min(days),
            "last_date": max(days),
            "independently_eligible_days": {k: len(v) for k, v in eligible.items()},
            "independent_overlap_days": independent_overlap,
            "common_hour_exclusions": independent_overlap - len(days),
            "complete_window_days": len(daily_complete) // len(keys),
            "sql_windows_verified": len(data["tables"]["daily"]),
        },
    }


def date_at_midnight(day, timezone):
    return datetime.combine(day, time(), timezone).astimezone(UTC)


def run(snapshot, output, report):
    from analysis.scheduling_report import plot, write_report

    data, digest = read_snapshot(snapshot)
    result = evaluate(data)
    output.mkdir(parents=True, exist_ok=True)
    venues = {r["venue_key"]: r for r in data["venues"]}
    membership = [
        {
            "venue_key": key,
            "venue_name": venues[key]["venue_name"],
            "distance_km": venues[key]["distance_km"],
            "monitor_key": g["monitor_key"],
            "series_representative": g["representative"],
            "venues_on_series": len(g["venue_keys"]),
        }
        for g in result["monitor_groups"]
        for key in g["venue_keys"]
    ]
    csv_write(output / "monitor_membership.csv", membership)
    for key in (
        "daily",
        "distributions",
        "contrasts",
        "complete_contrasts",
        "episodes",
    ):
        csv_write(output / f"{key}.csv", result[key])
    from analysis.uncertainty import FIELDS, compute

    representatives = [g["representative"] for g in result["monitor_groups"]]
    uncertainty = [
        {k: r[k] for k in FIELDS} for r in compute(result["daily"], representatives)
    ]
    csv_write(output / "uncertainty.csv", uncertainty)
    from analysis import hourly_profile

    _, extreme = hourly_profile.build(
        data["tables"]["hourly"],
        result["daily"],
        result["monitor_groups"],
        data["venues"],
        {k: tuple(v) for k, v in data["policy"]["windows"].items()},
        output,
    )
    summary = {k: v for k, v in result.items() if k not in ("daily", "episodes")}
    summary.update(
        snapshot_sha256=digest,
        source_query_id=data["query_id"],
        snapshot_utc=data["snapshot_utc"],
        s18_snapshot_sha256=data["s18_snapshot_sha256"],
        policy=data["policy"],
        venues=data["venues"],
        hourly_extreme=extreme,
    )
    (output / "summary.json").write_bytes(encoded(summary))
    plot(summary, output)
    write_report(summary, snapshot, output, report)
    print(
        json.dumps(
            {
                "report": str(report),
                "coverage": summary["coverage"],
                "overall": [
                    r
                    for r in summary["distributions"]
                    if r["season"] == "All" and r["day_type"] == "All"
                ],
                "episodes": summary["episode_summary"],
            }
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=PRIMARY_SNAPSHOT)
    parser.add_argument("--extract", action="store_true")
    parser.add_argument("--venues", nargs="+")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.venues and not args.extract:
        parser.error("--venues selects a cohort when extracting a new snapshot")
    if args.extract:
        capture(args.snapshot, args.venues)
    report = args.report or {
        PRIMARY_SNAPSHOT: PRIMARY_REPORT,
        PAIR_SNAPSHOT: PAIR_REPORT,
    }.get(args.snapshot.resolve(), args.snapshot.parent / "report.md")
    run(args.snapshot, args.snapshot.parent, report)


if __name__ == "__main__":
    main()
