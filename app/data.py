"""Bound read-only queries for the Snowflake S20 contract."""

import json
import logging
from contextlib import contextmanager
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import streamlit as st

from warehouse.recommendations import WEEKDAYS
from warehouse.serving_connection import connect_reader

LOG = logging.getLogger(__name__)
CHICAGO = ZoneInfo("America/Chicago")
PREFIX = "AIR_QUALITY.SERVING"


class DataUnavailable(RuntimeError):
    """The configured reader cannot currently supply a result."""


@contextmanager
def reader():
    import snowflake.connector

    try:
        with (
            connect_reader("air-quality:S21:streamlit") as conn,
            conn.cursor() as cursor,
        ):
            cursor.execute("USE SECONDARY ROLES NONE")
            yield cursor
    except (snowflake.connector.Error, OSError, KeyError, RuntimeError) as exc:
        LOG.warning(
            "Serving query failed (%s, %s)",
            type(exc).__name__,
            getattr(exc, "errno", None),
        )
        raise DataUnavailable("Snowflake is temporarily unavailable.") from exc


def fetch(cursor, query, params=()):
    cursor.execute(query, params)
    columns = [column[0].lower() for column in cursor.description]
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


@st.cache_data(ttl=300, max_entries=8, show_spinner=False)
def coverage():
    with reader() as cursor:
        return fetch(cursor, f"SELECT * FROM {PREFIX}.COVERAGE ORDER BY venue_name")


def scope_sql(release, keys, year, season, day_type):
    if not keys:
        raise ValueError("Select at least one venue")
    placeholders = ", ".join(["%s"] * len(keys))
    year_filter = "calendar_year IS NULL" if year is None else "calendar_year = %s"
    season_filter = "AND season = %s " if season is not None else ""
    where = (
        f"release_id = %s AND venue_key IN ({placeholders}) AND {year_filter} "
        f"{season_filter}AND day_type = %s"
    )
    params = (
        release,
        *keys,
        *(() if year is None else (year,)),
        *(() if season is None else (season,)),
        day_type,
    )
    return where, params


@st.cache_data(ttl=300, max_entries=64, show_spinner=False)
def comparison(release, keys, year, season, day_type):
    where, params = scope_sql(release, keys, year, season, day_type)
    with reader() as cursor:
        windows = fetch(
            cursor,
            f"""SELECT * FROM {PREFIX}.VENUE_WINDOW_SUMMARY
            WHERE {where} ORDER BY venue_name, local_start""",
            params,
        )
        paired = fetch(
            cursor,
            f"""SELECT * FROM {PREFIX}.PAIRED_WINDOW_DIFF
            WHERE {where} AND comparison = 'afternoon_minus_morning'
            ORDER BY venue_name""",
            params,
        )
        seasonal_where, seasonal_params = scope_sql(
            release, keys, year, None if season == "All" else season, day_type
        )
        distributions = fetch(
            cursor,
            f"""SELECT * FROM {PREFIX}.VENUE_SEASON_DISTRIBUTION
            WHERE {seasonal_where} ORDER BY venue_name, session_window, season""",
            seasonal_params,
        )
        episodes = fetch(
            cursor,
            f"""SELECT series_representative, venue_keys, venue_names,
            start_local_date, observed_hours FROM {PREFIX}.EPISODES
            WHERE release_id = %s
            ORDER BY start_utc""",
            (release,),
        )
    return (
        windows,
        paired,
        distributions,
        select_episodes(episodes, keys, year, season, day_type),
    )


def array(value):
    return json.loads(value) if isinstance(value, str) else list(value or [])


def select_episodes(episodes, keys, year, season, day_type):
    groups = ("Winter", "Spring", "Summer", "Fall")
    result = []
    for row in episodes:
        day = row["start_local_date"]
        weekday = day.weekday()
        day_group = "Weekend" if weekday >= 5 else "Weekday"
        if (
            not set(array(row["venue_keys"])).intersection(keys)
            or (year is not None and day.year != year)
            or (season != "All" and groups[(day.month % 12) // 3] != season)
            or day_type not in ("All", day_group, WEEKDAYS[weekday])
        ):
            continue
        result.append(row)
    return result


@st.cache_data(ttl=90, max_entries=4, show_spinner=False)
def live():
    with reader() as cursor:
        sensors = fetch(
            cursor, f"SELECT * FROM {PREFIX}.LIVE_SENSOR_LATEST ORDER BY sensor_id"
        )
        sites = fetch(
            cursor, f"SELECT * FROM {PREFIX}.AIRNOW_LATEST ORDER BY airnow_site_id"
        )
    return sensors, sites, datetime.now(UTC)


def local_time(value):
    if value is None:
        return "Unavailable"
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    value = value if value.tzinfo else value.replace(tzinfo=UTC)
    return value.astimezone(CHICAGO).strftime("%b %d, %Y · %I:%M %p %Z")
