"""Decision rules shared by the visitor dashboard and read-only MCP tool."""

from collections import defaultdict
from datetime import UTC, datetime
from math import isfinite
from zoneinfo import ZoneInfo

CHICAGO = ZoneInfo("America/Chicago")
WEEKDAYS = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
SEASONS = (
    "Winter",
    "Winter",
    "Spring",
    "Spring",
    "Spring",
    "Summer",
    "Summer",
    "Summer",
    "Fall",
    "Fall",
    "Fall",
    "Winter",
)
LIVE_METRICS = (
    (
        "PurpleAir corrected PM2.5",
        "µg/m³",
        "purpleair",
        "purpleair_sensor_id",
        "purpleair_corrected_pm25_ug_m3",
    ),
    (
        "AirNow preliminary PM2.5 AQI",
        "AQI",
        "airnow",
        "airnow_site_id",
        "preliminary_nowcast_aqi",
    ),
    (
        "AirNow hourly PM2.5",
        "µg/m³",
        "airnow",
        "airnow_site_id",
        "airnow_hourly_pm25_ug_m3",
    ),
)


def chicago_today():
    return datetime.now(CHICAGO).date()


def planning_scope(target):
    return SEASONS[target.month - 1], "Weekend" if target.weekday() >= 5 else "Weekday"


def leaders(rows):
    if not rows:
        return []
    lowest = min(row["value"] for row in rows)
    return sorted(
        (row for row in rows if row["value"] == lowest),
        key=lambda row: (row["venue_name"], row.get("session_window", "")),
    )


def current_choice(venues, metric):
    """Rank only fresh, comparable readings, requiring two distinct monitors."""
    options = []
    for priority, (name, unit, source, monitor_key, value_key) in enumerate(
        LIVE_METRICS
    ):
        if (metric == "aqi" and unit != "AQI") or (metric == "pm25" and unit == "AQI"):
            continue
        hours = defaultdict(list)
        for venue in venues:
            monitor = venue.get(monitor_key)
            value = venue.get(value_key)
            observed = venue.get(f"{source}_hour_utc")
            if (
                venue.get(f"{source}_freshness") != "fresh"
                or monitor is None
                or value is None
                or not observed
                or not isfinite(value)
            ):
                continue
            hour = datetime.fromisoformat(observed)
            hour = (hour if hour.tzinfo else hour.replace(tzinfo=UTC)).astimezone(UTC)
            digits = 0 if unit == "AQI" else 2
            hours[hour].append(
                {
                    "venue_name": venue["venue_name"],
                    "venue_key": venue["venue_key"],
                    "monitor": monitor,
                    "distance_km": venue.get(f"{source}_distance_km"),
                    "value": round(max(0, value), digits),
                }
            )
        for hour, rows in hours.items():
            count = len({row["monitor"] for row in rows})
            if count >= 2:
                options.append((hour, -priority, name, unit, count, rows))
    if not options:
        return {"status": "insufficient_coverage", "eligible_parks": len(venues)}
    hour, _, name, unit, count, rows = max(options)
    return {
        "status": "ranked",
        "leaders": leaders(rows),
        "source": name,
        "unit": unit,
        "observed_hour_utc": hour.isoformat(),
        "compared_parks": len(rows),
        "compared_monitors": count,
        "eligible_parks": len(venues),
    }


def historical_choice(rows):
    candidates = [
        {
            "venue_name": row["venue_name"],
            "venue_key": row["venue_key"],
            "monitor": row["series_representative"],
            "session_window": row["session_window"],
            "value": round(row["mean_pm25_ug_m3"], 2),
        }
        for row in rows
        if row["paired_days"] > 0
        and row["mean_pm25_ug_m3"] is not None
        and isfinite(row["mean_pm25_ug_m3"])
    ]
    if not candidates:
        return {"status": "insufficient_coverage"}
    return {
        "status": "ranked",
        "leaders": leaders(candidates),
        "paired_days": rows[0]["paired_days"],
        "compared_parks": len({row["venue_key"] for row in candidates}),
        "compared_monitors": len({row["monitor"] for row in candidates}),
        "first_date": rows[0]["first_date"],
        "last_date": rows[0]["last_date"],
        "source": "EPA AirData",
        "unit": "µg/m³",
    }
