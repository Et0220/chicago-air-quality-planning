"""Reconcile S20 against S19 and measure the real APP_READER queries."""

import json
import math
from collections import defaultdict
from datetime import date
from time import perf_counter

from analysis.quality import rows
from analysis.scheduling import summaries
from warehouse.connection import connect
from warehouse.recommendations import WEEKDAYS
from warehouse.serving import ROLE, SCHEMA, VIEWS

DIST = {
    "paired_days": "days",
    "observation_hours": "observation_hours",
    "mean_pm25_ug_m3": "mean",
    "p10_pm25_ug_m3": "p10",
    "p25_pm25_ug_m3": "p25",
    "median_pm25_ug_m3": "median",
    "p75_pm25_ug_m3": "p75",
    "p90_pm25_ug_m3": "p90",
}
SUMMARY = {
    **{
        k: v
        for k, v in DIST.items()
        if k
        in ("paired_days", "observation_hours", "mean_pm25_ug_m3", "median_pm25_ug_m3")
    },
    "elevated_hours": "elevated_hours",
    "elevated_hour_fraction": "elevated_hour_fraction",
}
CONTRAST = {
    "paired_days": "days",
    "mean_diff_ug_m3": "mean",
    "median_diff_ug_m3": "median",
    "p25_diff_ug_m3": "p25",
    "p75_diff_ug_m3": "p75",
    "days_lower": "days_lower",
    "days_higher": "days_higher",
    "days_tied": "days_tied",
}
WINDOW_KEYS = ("venue_key", "session_window", "season", "day_type")
CONTRAST_KEYS = (
    "venue_key",
    "comparison_venue_key",
    "comparison",
    "season",
    "day_type",
)
AGGREGATE_DAYS = "day_type IN ('All', 'Weekday', 'Weekend')"


def equal(actual, expected):
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        return actual is not None and math.isclose(
            float(actual), expected, abs_tol=1e-8
        )
    return actual == expected


def reconcile(actual, expected, keys, fields):
    index = {tuple(r[k] for k in keys): r for r in expected}
    seen = set()
    for row in actual:
        key = tuple(row[k] for k in keys)
        if key not in index or key in seen:
            raise ValueError(f"Unexpected or duplicate serving row: {key}")
        seen.add(key)
        source = index[key]
        for name, origin in fields.items():
            if not equal(row[name], source[origin]):
                raise ValueError(
                    f"Serving metric mismatch at {key}, {name}: "
                    f"{row[name]} != {source[origin]}"
                )
    if seen != index.keys() or len(index) != len(expected):
        raise ValueError("Serving row keys do not match the reference dataset")


def orient(row):
    result = dict(row, comparison_venue_key=row["comparison_venue"])
    a, b = row["venue_key"], row["comparison_venue"]
    if b and a < b:
        result.update(
            venue_key=b,
            comparison_venue_key=a,
            mean=-row["mean"],
            median=-row["median"],
            p25=-row["p75"],
            p75=-row["p25"],
            days_lower=row["days_higher"],
            days_higher=row["days_lower"],
        )
    return result


def verify_weekdays(cur, prefix, bundle):
    groups = defaultdict(list)
    for row in bundle["days"]:
        local_date = date.fromisoformat(row["local_date"])
        weekday = WEEKDAYS[local_date.weekday()]
        groups[None, weekday].append(row)
        groups[local_date.year, weekday].append(row)

    keys = sorted({row["venue_key"] for row in bundle["days"]})
    series = sorted({m["representative"] for m in bundle["stats"]["monitor_groups"]})
    distributions, contrasts = [], []
    for (year, weekday), daily in groups.items():
        windows, pairs = summaries(daily, keys, series)
        for r in windows:
            if r["day_type"] == "All":
                distributions.append(
                    dict(
                        r,
                        calendar_year=year,
                        day_type=weekday,
                        session_window=r["window"],
                    )
                )
        for r in pairs:
            if r["day_type"] == "All":
                contrasts.append(dict(orient(r), calendar_year=year, day_type=weekday))

    for view, expected, index, metrics in (
        ("VENUE_WINDOW_SUMMARY", distributions, WINDOW_KEYS, SUMMARY),
        (
            "VENUE_SEASON_DISTRIBUTION",
            [r for r in distributions if r["season"] != "All"],
            WINDOW_KEYS,
            DIST,
        ),
        ("PAIRED_WINDOW_DIFF", contrasts, CONTRAST_KEYS, CONTRAST),
    ):
        actual = rows(
            cur, f"SELECT * FROM {prefix}.{view} WHERE NOT ({AGGREGATE_DAYS})"
        )
        reconcile(actual, expected, (*index, "calendar_year"), metrics)
    return len(distributions), len(contrasts)


def verify_historical(cur, cfg, bundle):
    prefix = f"{cfg['database']}.{SCHEMA}"
    stats = bundle["stats"]
    cov = rows(cur, f"SELECT * FROM {prefix}.COVERAGE")
    if {r["release_id"] for r in cov} != {bundle["release"]["release_id"]}:
        raise ValueError("Serving views did not read the intended release")
    fields = (
        "venue_name",
        "epa_monitor_key",
        "epa_distance_km",
        "historical_status",
        "airnow_site_id",
        "purpleair_sensor_id",
        "nearest_epa_distance_km",
        "series_representative",
        "venues_on_series",
    )
    reconcile(cov, bundle["venues"], ("venue_key",), {k: k for k in fields})
    for row in cov:
        if row["shared_monitor"] != ((row["venues_on_series"] or 0) > 1):
            raise ValueError("Shared monitor display flag disagrees with membership")
    distributions = [
        dict(r, session_window=r["window"]) for r in stats["distributions"]
    ]
    summary = rows(
        cur,
        f"SELECT * FROM {prefix}.VENUE_WINDOW_SUMMARY "
        f"WHERE calendar_year IS NULL AND {AGGREGATE_DAYS}",
    )
    reconcile(summary, distributions, WINDOW_KEYS, SUMMARY)
    seasonal = rows(
        cur,
        f"SELECT * FROM {prefix}.VENUE_SEASON_DISTRIBUTION "
        f"WHERE calendar_year IS NULL AND {AGGREGATE_DAYS}",
    )
    reconcile(
        seasonal, [r for r in distributions if r["season"] != "All"], WINDOW_KEYS, DIST
    )
    contrasts = rows(
        cur,
        f"SELECT * FROM {prefix}.PAIRED_WINDOW_DIFF "
        f"WHERE calendar_year IS NULL AND {AGGREGATE_DAYS}",
    )
    reconcile(
        contrasts,
        [orient(r) for r in stats["contrasts"]],
        CONTRAST_KEYS,
        CONTRAST,
    )
    episodes = rows(cur, f"SELECT * FROM {prefix}.EPISODES")
    membership = {
        g["representative"]: sorted(g["venue_keys"]) for g in stats["monitor_groups"]
    }
    for r in episodes:
        r["start_utc"] = r["start_utc"].isoformat(sep=" ")
        r["end_exclusive_utc"] = r["end_exclusive_utc"].isoformat(sep=" ")
        venue_keys = r["venue_keys"]
        if isinstance(venue_keys, str):
            venue_keys = json.loads(venue_keys)
        if venue_keys != membership[r["series_representative"]]:
            raise ValueError("Episode venue membership disagrees with S19")
    reconcile(
        episodes,
        [dict(r, series_representative=r["venue_key"]) for r in bundle["episodes"]],
        ("series_representative", "start_utc"),
        {
            "end_exclusive_utc": "end_exclusive_utc",
            "observed_hours": "observed_hours",
            "peak_pm25_ug_m3": "peak_pm25",
            "start_adjacent_hour_missing": "start_adjacent_hour_missing",
            "end_adjacent_hour_missing": "end_adjacent_hour_missing",
        },
    )
    annual = rows(
        cur,
        f"""SELECT venue_key, session_window, calendar_year, paired_days,
        observation_hours, mean_pm25_ug_m3 FROM {prefix}.VENUE_WINDOW_SUMMARY
        WHERE calendar_year IS NOT NULL AND season='All' AND day_type='All'""",
    )
    expected = defaultdict(list)
    for d in bundle["days"]:
        for w in ("morning", "afternoon"):
            expected[d["venue_key"], w, int(d["local_date"][:4])].append(d)
    for row in annual:
        key = row["venue_key"], row["session_window"], row["calendar_year"]
        samples = expected.pop(key)
        w = row["session_window"]
        if (
            row["paired_days"] != len(samples)
            or row["observation_hours"] != sum(d[w + "_n"] for d in samples)
            or not equal(
                row["mean_pm25_ug_m3"],
                math.fsum(d[w + "_mean"] for d in samples) / len(samples),
            )
        ):
            raise ValueError(f"Annual coverage or metric mismatch: {key}")
    if expected:
        raise ValueError("Some calendar-year rows are missing")
    weekday_windows, weekday_contrasts = verify_weekdays(cur, prefix, bundle)
    return {
        "coverage_rows": len(cov),
        "window_rows_all_years": len(summary),
        "season_rows_all_years": len(seasonal),
        "paired_rows_all_years": len(contrasts),
        "episodes": len(episodes),
        "annual_checks": len(annual),
        "weekday_window_checks": weekday_windows,
        "weekday_contrast_checks": weekday_contrasts,
    }


def check(cfg, bundle):
    from snowflake.connector.errors import ProgrammingError

    db, wh = cfg["database"], cfg["warehouse"]
    prefix = f"{db}.{SCHEMA}"
    with connect(cfg, bootstrap=True) as conn, conn.cursor() as cur:
        grants = rows(cur, f"SHOW GRANTS TO ROLE {ROLE}")
    actual_grants = {(r["privilege"], r["granted_on"], r["name"]) for r in grants}
    expected_grants = {
        ("USAGE", "WAREHOUSE", wh),
        ("USAGE", "DATABASE", db),
        ("USAGE", "SCHEMA", prefix),
        *(("SELECT", "VIEW", f"{prefix}.{name}") for name in VIEWS),
    }
    if actual_grants != expected_grants:
        raise ValueError("APP_READER does not match the serving grant allowlist")
    queries = {
        "VENUE_WINDOW_SUMMARY": "WHERE season='All' AND day_type='All' "
        "AND calendar_year IS NULL ORDER BY venue_key, session_window",
        "VENUE_SEASON_DISTRIBUTION": "WHERE calendar_year=2025 AND day_type='All' "
        "AND season='Summer' ORDER BY venue_key, session_window",
        "PAIRED_WINDOW_DIFF": "WHERE calendar_year IS NULL AND season='All' "
        "AND day_type='All' ORDER BY venue_key, comparison",
        "EPISODES": "WHERE ARRAY_CONTAINS('douglass_park'::VARIANT, venue_keys) "
        "ORDER BY start_utc",
        "LIVE_SENSOR_LATEST": "ORDER BY sensor_id",
        "AIRNOW_LATEST": "ORDER BY airnow_site_id",
        "COVERAGE": "ORDER BY venue_key",
    }
    blocked, runs = [], []
    with connect(cfg) as conn, conn.cursor() as cur:
        cur.execute("USE SECONDARY ROLES NONE")
        if cur.execute("SELECT CURRENT_ROLE()").fetchone()[0] != ROLE:
            raise ValueError("Expected an isolated APP_READER session")
        cur.execute("ALTER SESSION SET USE_CACHED_RESULT=FALSE")
        historical = verify_historical(cur, cfg, bundle)
        for target in (
            "ANALYTICS.FACT_EPA_HOURLY",
            "BRONZE.LIVE_RECORD",
            "SILVER.PA_HOURLY",
            "SERVING_DATA.S19_DAY",
        ):
            try:
                cur.execute(f"SELECT 1 FROM {db}.{target} LIMIT 1")
            except ProgrammingError as exc:
                if exc.errno not in (2003, 3001):
                    raise
                blocked.append(target)
            else:
                raise ValueError(f"APP_READER could access {target}")
        for _ in range(3):
            for view, suffix in queries.items():
                start = perf_counter()
                fetched = rows(cur, f"SELECT * FROM {prefix}.{view} {suffix}")
                elapsed = perf_counter() - start
                runs.append(
                    dict(
                        view=view,
                        seconds=elapsed,
                        rows=len(fetched),
                        query_id=cur.sfqid,
                    )
                )
                if not fetched:
                    raise ValueError(f"Empty representative result on {view}")
                if view == "LIVE_SENSOR_LATEST":
                    if len(fetched) != len({r["sensor_id"] for r in fetched}):
                        raise ValueError("Duplicate sensor rows")
                    for r in fetched:
                        if r["pm25_corrected_ug_m3"] is not None and (
                            r["pm25_display_ug_m3"] != max(0, r["pm25_corrected_ug_m3"])
                            or r["observed_hour_utc"] > r["latest_closed_hour_utc"]
                        ):
                            raise ValueError("Invalid live sensor estimate")
                if view == "AIRNOW_LATEST":
                    if len(fetched) != len({r["airnow_site_id"] for r in fetched}):
                        raise ValueError("Duplicate AirNow rows")
                    for r in fetched:
                        if (
                            not r["is_preliminary"]
                            or (
                                not r["aqi_usable"]
                                and r["preliminary_nowcast_aqi"] is not None
                            )
                            or (
                                not r["concentration_usable"]
                                and r["pm25_ug_m3"] is not None
                            )
                        ):
                            raise ValueError("AirNow freshness/quality label missing")
    max_elapsed = max(r["seconds"] for r in runs)
    return {
        "status": "verified" if max_elapsed < 5 else "latency_failed",
        "release_id": bundle["release"]["release_id"],
        "role": ROLE,
        "warehouse": wh,
        "max_seconds": max_elapsed,
        "runs": runs,
        "historical_validation": historical,
        "source_access_denied": blocked,
        "role_grants": sorted(actual_grants),
        "result_cache_enabled": False,
    }
