"""Snowflake S20 query operations for the local MCP server."""

import json
import logging
import os
from contextlib import contextmanager
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any, Literal

from warehouse.connection import environment, settings
from warehouse.mcp_sql import bounded_select
from warehouse.recommendations import current_choice, historical_choice, planning_scope
from warehouse.serving_connection import connect_reader
from warehouse.sql import ROOT

LOG = logging.getLogger(__name__)
Season = Literal["All", "Winter", "Spring", "Summer", "Fall"]
Window = Literal["both", "morning", "afternoon"]
DayType = Literal[
    "All",
    "Weekday",
    "Weekend",
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
]
RecommendationMode = Literal["current", "historical"]
LiveMetric = Literal["auto", "pm25", "aqi"]


def output_value(name, value):
    if isinstance(value, datetime):
        if name.endswith("_utc") and value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


class Reader:
    """All MCP tool calls run through the same isolated reader role."""

    def __init__(self, cfg, cursor):
        self.cursor = cursor
        self.prefix = f"{cfg['database']}.SERVING"
        self.database = cfg["database"]
        self.query_ids = []

    def rows(self, statement, params=()):
        # Literal percent signs in ad hoc SELECTs should reach Snowflake unchanged.
        if params:
            self.cursor.execute(statement, params)
        else:
            self.cursor.execute(statement)
        self.query_ids.append(self.cursor.sfqid)
        columns = [c[0].lower() for c in self.cursor.description]
        if len(set(columns)) != len(columns):
            raise ValueError("Name duplicate output columns with distinct aliases")
        return [
            {key: output_value(key, val) for key, val in zip(columns, row, strict=True)}
            for row in self.cursor.fetchall()
        ]

    def result(self, **data):
        return {**data, "query_ids": self.query_ids, "snowflake_role": "APP_READER"}


@contextmanager
def reader():
    from snowflake.connector.errors import Error

    try:
        app_mode = os.getenv("AIR_QUALITY_APP_AUTH") == "gcp"
        tag = "air-quality:S21:mcp" if app_mode else "air-quality:S22:mcp"
        with connect_reader(tag) as conn, conn.cursor() as cursor:
            cursor.execute("USE SECONDARY ROLES NONE")
            cursor.execute("ALTER SESSION SET STATEMENT_TIMEOUT_IN_SECONDS = 20")
            yield Reader(
                {"database": "AIR_QUALITY" if app_mode else settings()["database"]},
                cursor,
            )
    except (Error, OSError, RuntimeError) as exc:
        LOG.warning(
            "MCP reader failed (%s, %s)",
            type(exc).__name__,
            getattr(exc, "errno", None),
        )
        raise ValueError(
            "Snowflake reader is unavailable. Verify the local connection and role."
        ) from exc


def normalized_keys(keys):
    if keys is None:
        return ()
    result = tuple(dict.fromkeys(key.strip().lower() for key in keys))
    if (
        not result
        or len(result) > 15
        or any(not key or len(key) > 60 for key in result)
    ):
        raise ValueError("Pass one to 15 venue keys from list_venues")
    return result


def key_filter(alias, keys):
    if not keys:
        return ""
    return f"AND {alias}.venue_key IN ({', '.join('%s' for _ in keys)})"


def get_coverage(db, keys):
    rows = db.rows(
        f"""SELECT release_id, venue_key, venue_name, activity_point,
        historical_status, epa_monitor_key, epa_distance_km, nearest_epa_distance_km,
        shared_monitor, series_representative, in_historical_comparison,
        independent_paired_days, shared_days, first_shared_date, last_shared_date,
        airnow_site_id, airnow_status, airnow_distance_km, purpleair_sensor_id,
        purpleair_status, purpleair_distance_km
        FROM {db.prefix}.COVERAGE c WHERE TRUE {key_filter("c", keys)}
        ORDER BY venue_name""",
        keys,
    )
    require_keys(keys, rows)
    return rows


def require_keys(keys, rows):
    absent = set(keys) - {r["venue_key"] for r in rows}
    if absent:
        raise ValueError("Unknown venue key: " + ", ".join(sorted(absent)))


def list_venues() -> dict[str, Any]:
    with reader() as db:
        rows = get_coverage(db, ())
        cols = (
            "venue_key",
            "venue_name",
            "historical_status",
            "in_historical_comparison",
            "epa_monitor_key",
            "epa_distance_km",
            "shared_monitor",
        )
        return db.result(venues=[{k: row[k] for k in cols} for row in rows])


def coverage(venue_keys: list[str] | None = None) -> dict[str, Any]:
    keys = normalized_keys(venue_keys)
    with reader() as db:
        return db.result(venues=get_coverage(db, keys))


def compare_venues(
    venue_keys: list[str] | None = None,
    season: Season = "All",
    window: Window = "both",
    year: int | None = None,
    day_type: DayType = "All",
) -> dict[str, Any]:
    keys = normalized_keys(venue_keys)
    if year is not None and not 1900 <= year <= 2100:
        raise ValueError("Use a calendar year between 1900 and 2100")
    with reader() as db:
        cov = get_coverage(db, keys)
        chosen = [r for r in cov if r["in_historical_comparison"]]
        outside = [r["venue_key"] for r in cov if not r["in_historical_comparison"]]
        filters = {
            "season": season,
            "window": window,
            "calendar_year": year,
            "day_type": day_type,
        }
        windows, changes, differences = [], [], []
        release = cov[0]["release_id"] if cov else None
        if chosen:
            tracked = tuple(r["venue_key"] for r in chosen)
            reps = tuple(dict.fromkeys(r["series_representative"] for r in chosen))
            year_where = (
                "calendar_year IS NULL" if year is None else "calendar_year = %s"
            )
            scope = (
                "WHERE release_id = %s AND season = %s AND day_type = %s "
                f"AND {year_where}"
            )
            args = (release, season, day_type, *(() if year is None else (year,)))
            time_filter = "" if window == "both" else "AND session_window = %s"
            window_args = () if window == "both" else (window,)
            windows = db.rows(
                f"""SELECT * FROM {db.prefix}.VENUE_WINDOW_SUMMARY c
                {scope} {key_filter("c", tracked)} {time_filter}
                ORDER BY venue_name, local_start""",
                (*args, *tracked, *window_args),
            )
            changes = db.rows(
                f"""SELECT venue_key, venue_name, epa_monitor_key,
                shared_monitor, paired_days, mean_diff_ug_m3, median_diff_ug_m3,
                days_lower, days_higher, days_tied
                FROM {db.prefix}.PAIRED_WINDOW_DIFF c {scope} {key_filter("c", tracked)}
                AND comparison = 'afternoon_minus_morning' ORDER BY venue_name""",
                (*args, *tracked),
            )
            if len(reps) > 1:
                targets = ", ".join(["%s"] * len(reps))
                comparisons = (
                    ("morning", "afternoon") if window == "both" else (window,)
                )
                differences = db.rows(
                    f"""SELECT venue_key, comparison_venue_key,
                    comparison AS session_window, paired_days, mean_diff_ug_m3,
                    median_diff_ug_m3 FROM {db.prefix}.PAIRED_WINDOW_DIFF c {scope}
                    {key_filter("c", reps)} AND comparison_venue_key IN ({targets})
                    AND comparison IN ({", ".join("%s" for _ in comparisons)})
                    ORDER BY venue_key, comparison_venue_key, comparison""",
                    (*args, *reps, *reps, *comparisons),
                )
        present = {r["venue_key"] for r in windows}
        return db.result(
            filters=filters,
            release_id=release,
            pm25_unit="µg/m³",
            window_means=windows,
            afternoon_minus_morning=changes,
            between_monitor_differences=differences,
            between_monitor_direction="venue_key minus comparison_venue_key",
            outside_historical_comparison=outside if keys else [],
            no_rows_for_scope=[
                r["venue_key"] for r in chosen if r["venue_key"] not in present
            ],
            shared_monitor_note="Venues on the same series use the same observations.",
        )


def get_episodes(
    venue_keys: list[str] | None = None, years: list[int] | None = None, limit: int = 30
) -> dict[str, Any]:
    keys = normalized_keys(venue_keys)
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    yr = tuple(dict.fromkeys(years or ()))
    if len(yr) > 20 or any(not 1900 <= y <= 2100 for y in yr):
        raise ValueError("Use up to 20 calendar years between 1900 and 2100")
    with reader() as db:
        cov = get_coverage(db, keys)
        if not cov:
            return db.result(episodes=[], episode_count=0)
        sql = "WHERE release_id = %s"
        if keys:
            criteria = " OR ".join(
                "ARRAY_CONTAINS(%s::VARIANT, venue_keys)" for _ in keys
            )
            sql += f" AND ({criteria})"
        if yr:
            sql += " AND calendar_year IN (" + ",".join("%s" for _ in yr) + ")"
        params = (cov[0]["release_id"], *keys, *yr)
        counts = db.rows(
            f"""SELECT COUNT(*) AS episode_count,
            COALESCE(SUM(observed_hours), 0) AS elevated_observed_hours,
            MAX(observed_hours) AS longest_observed_hours,
            MAX(elevated_threshold_ug_m3) AS threshold_ug_m3
            FROM {db.prefix}.EPISODES {sql}""",
            params,
        )[0]
        details = db.rows(
            f"""SELECT * FROM {db.prefix}.EPISODES {sql}
            ORDER BY start_utc DESC, series_representative LIMIT {limit}""",
            params,
        )
        for row in details:
            for col in ("venue_keys", "venue_names"):
                if isinstance(row[col], str):
                    row[col] = json.loads(row[col])
        return db.result(
            release_id=cov[0]["release_id"],
            **counts,
            episodes=details,
            truncated=counts["episode_count"] > len(details),
            date_scope="Chicago episode start date",
            outside_historical_comparison=[
                r["venue_key"]
                for r in cov
                if keys and not r["in_historical_comparison"]
            ],
        )


def live_conditions(venue_keys: list[str] | None = None) -> dict[str, Any]:
    keys = normalized_keys(venue_keys)
    with reader() as db:
        rows = db.rows(
            f"""SELECT c.venue_key, c.venue_name, c.purpleair_sensor_id,
            c.purpleair_distance_km,
            p.pm25_corrected_ug_m3 AS purpleair_corrected_pm25_ug_m3,
            p.observed_hour_utc AS purpleair_hour_utc, p.is_stale AS purpleair_is_stale,
            p.freshness_status AS purpleair_freshness, p.valid_report_count,
            c.airnow_site_id, c.airnow_distance_km,
            a.pm25_ug_m3 AS airnow_hourly_pm25_ug_m3,
            a.preliminary_nowcast_aqi, a.observed_hour_utc AS airnow_hour_utc,
            a.is_stale AS airnow_is_stale, a.freshness_status AS airnow_freshness,
            a.observation_status AS airnow_observation_status
            FROM {db.prefix}.COVERAGE c
            LEFT JOIN {db.prefix}.LIVE_SENSOR_LATEST p
                ON c.purpleair_sensor_id=p.sensor_id
            LEFT JOIN {db.prefix}.AIRNOW_LATEST a ON c.airnow_site_id=a.airnow_site_id
            WHERE TRUE {key_filter("c", keys)} ORDER BY c.venue_name""",
            keys,
        )
        require_keys(keys, rows)
        return db.result(
            venues=rows,
            note="Snowflake latest available hours. Check each "
            "freshness field. AirNow AQI is preliminary and unitless.",
        )


def recommend_park(
    mode: RecommendationMode = "current",
    venue_keys: list[str] | None = None,
    metric: LiveMetric = "auto",
    target_date: date | None = None,
    season: Season = "All",
    day_type: DayType = "All",
    window: Window = "both",
    year: int | None = None,
) -> dict[str, Any]:
    if mode == "current":
        result = live_conditions(venue_keys)
        choice = current_choice(result["venues"], metric)
        basis = {"metric": metric}
    else:
        if target_date is not None:
            season, day_type = planning_scope(target_date)
        result = compare_venues(venue_keys, season, window, year, day_type)
        choice = historical_choice(result["window_means"])
        basis = {
            **result["filters"],
            "target_date": target_date.isoformat() if target_date else None,
        }
    return {
        **choice,
        "mode": mode,
        "basis": basis,
        "release_id": result.get("release_id"),
        "query_ids": result["query_ids"],
        "snowflake_role": result["snowflake_role"],
    }


def run_sql(sql: str, limit: int = 50) -> dict[str, Any]:
    environment(ROOT / ".env")
    statement, cap = bounded_select(sql, limit, database=settings()["database"])
    with reader() as db:
        rows = db.rows(statement)
        return db.result(
            rows=rows[:cap],
            returned_rows=min(len(rows), cap),
            truncated=len(rows) > cap,
            limit=cap,
        )
