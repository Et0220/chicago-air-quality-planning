from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from analysis.scheduling import (
    episodes,
    evaluate,
    group_hours,
    monitor_groups,
    pair_dates,
    verify_daily,
)

POLICY = {
    "timezone": "America/Chicago",
    "windows": {"morning": [6, 9], "afternoon": [16, 19]},
    "minimum_hours_per_window": 2,
    "elevated_pm25_ug_m3": 35,
}


def row(venue, timestamp, value):
    instant = datetime.fromisoformat(timestamp)
    local = instant.astimezone(ZoneInfo(POLICY["timezone"]))
    window = next(
        (
            w
            for w, (start, stop) in POLICY["windows"].items()
            if start <= local.hour < stop
        ),
        None,
    )
    return dict(
        venue_key=venue,
        observed_hour_utc=timestamp,
        pm25=value,
        local_date=local.date().isoformat(),
        local_hour=local.hour,
        session_window=window,
    )


def test_pairing_filters_insufficient_exact_overlap_and_uses_equal_window_hours():
    data = []
    for day in (1, 2):
        # Chicago is UTC-6 on these dates.
        for key, morning in (
            ("a", (12, 13)),
            ("b", (13, 14) if day == 1 else (12, 13)),
        ):
            for hour in morning:
                data.append(row(key, f"2025-12-{day:02}T{hour:02}:00:00Z", 8))
            for hour in (22, 23):
                data.append(row(key, f"2025-12-{day:02}T{hour:02}:00:00Z", 4))
    # UTC midnight is still the previous local date. Only one venue has it.
    data.append(row("a", "2025-12-03T00:00:00Z", 300))
    paired, coverage = pair_dates(group_hours(data, POLICY), ("a", "b"), POLICY)
    assert coverage == {
        "a": {"2025-12-01", "2025-12-02"},
        "b": {"2025-12-01", "2025-12-02"},
    }
    assert len(paired) == 2
    for r in paired:
        assert r["local_date"] == "2025-12-02"
        assert r["morning_n"] == r["afternoon_n"] == 2
        assert r["afternoon_minus_morning"] == -4


def test_episodes_break_at_threshold_missing_hour_and_excluded_date():
    data = [
        row("a", stamp, value)
        for stamp, value in (
            ("2025-12-02T23:00:00Z", 40),
            ("2025-12-03T00:00:00Z", 50),
            ("2025-12-03T01:00:00Z", 35),
            ("2025-12-03T02:00:00Z", 42),
            ("2025-12-03T04:00:00Z", 43),
            ("2025-12-03T05:00:00Z", 44),
            ("2025-12-03T06:00:00Z", 45),
        )
    ]
    runs = episodes(group_hours(data, POLICY)["a"], {"2025-12-02"}, 35)
    assert [r["observed_hours"] for r in runs] == [2, 1, 2]
    assert [r["peak_pm25"] for r in runs] == [50, 42, 44]
    assert not runs[0]["end_adjacent_hour_missing"]
    assert runs[1]["end_adjacent_hour_missing"]
    assert runs[2]["start_adjacent_hour_missing"]
    assert runs[2]["end_exclusive_utc"] == "2025-12-03T06:00:00+00:00"


def test_repeated_local_hour_at_dst_is_two_consecutive_utc_hours():
    rows = [
        row("a", stamp, 40)
        for stamp in (
            "2025-11-02T06:00:00Z",
            "2025-11-02T07:00:00Z",
        )
    ]
    assert [r["local_hour"] for r in rows] == [1, 1]
    runs = episodes(group_hours(rows, POLICY)["a"], {"2025-11-02"}, 35)
    assert len(runs) == 1 and runs[0]["observed_hours"] == 2


def test_duplicate_venue_hour_and_unreconciled_sql_fail():
    r = row("a", "2025-12-02T12:00:00Z", 8)
    with pytest.raises(ValueError, match="Duplicate"):
        group_hours([r, r], POLICY)
    paired = [
        {
            "venue_key": "a",
            "local_date": "2025-12-02",
            "morning_n": 2,
            "morning_mean": 8,
            "afternoon_n": 2,
            "afternoon_mean": 4,
        }
    ]
    with pytest.raises(ValueError, match="incomplete"):
        verify_daily(paired, [])
    with pytest.raises(ValueError, match="disagree"):
        verify_daily(
            paired,
            [
                {
                    "venue_key": "a",
                    "local_date": "2025-12-02",
                    "session_window": "morning",
                    "n_hours": 2,
                    "mean_pm25": 18,
                }
            ],
        )


def test_five_venues_use_all_common_hours_and_count_shared_series_once():
    venues = [
        {"venue_key": key, "assigned_id": mid, "latitude": 41.8, "longitude": -87.7}
        for key, mid in (
            ("a", "one"),
            ("b", "two"),
            ("c", "shared"),
            ("d", "shared"),
            ("e", "four"),
        )
    ]
    data = []
    for venue in venues:
        key, mid = venue["venue_key"], venue["assigned_id"]
        for day in (1, 2):
            # The fifth venue has two morning hours on day one, but only one
            # overlaps the other venues. Day two overlaps at all sites.
            hours = (13, 14, 22, 23) if key == "e" and day == 1 else (12, 13, 22, 23)
            for h in hours:
                stamp = f"2025-12-{day:02}T{h:02}:00:00Z"
                data.append(
                    dict(
                        row(key, stamp, 40 if h < 15 else 10),
                        monitor_key=mid,
                        row_hash=mid + stamp,
                    )
                )
    sql_daily = [
        {
            "venue_key": v["venue_key"],
            "local_date": "2025-12-02",
            "session_window": w,
            "n_hours": 2,
            "mean_pm25": value,
        }
        for v in venues
        for w, value in (("morning", 40), ("afternoon", 10))
    ]
    result = evaluate(
        {
            "policy": POLICY,
            "venues": venues,
            "tables": {"hourly": data, "daily": sql_daily},
        }
    )
    assert result["coverage"]["shared_days"] == 1
    assert result["coverage"]["common_hour_exclusions"] == 1
    assert len(result["daily"]) == 5 and len(result["episodes"]) == 4
    assert result["monitor_groups"][2]["venue_keys"] == ["c", "d"]
    overall = [
        r
        for r in result["contrasts"]
        if r["season"] == r["day_type"] == "All" and r["comparison"] == "morning"
    ]
    assert len(overall) == 6
    assert all(r["venue_key"] != "d" and r["comparison_venue"] != "d" for r in overall)
    one_shared = next(r for r in data if r["venue_key"] == "d")
    one_shared["row_hash"] = "different"
    with pytest.raises(ValueError, match="Shared monitor data disagree"):
        monitor_groups(venues, group_hours(data, POLICY))
