from datetime import UTC, date, datetime
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
pytest.importorskip("plotly")

from streamlit.testing.v1 import AppTest

from app import charts, data

DASHBOARD = Path(__file__).resolve().parents[1] / "app/dashboard.py"


def venue(key, name, *, primary=True, representative=None):
    return {
        "release_id": "test-release",
        "venue_key": key,
        "venue_name": name,
        "in_historical_comparison": primary,
        "series_representative": (representative or key) if primary else None,
        "first_shared_date": date(2025, 2, 1),
        "last_shared_date": date(2026, 4, 30),
        "historical_status": "primary" if primary else "coverage_gap_distance",
    }


def test_comparison_empty_filter_and_coverage_gap(monkeypatch):
    venues = [
        venue("portage_park", "Portage Park"),
        venue("marquette_park", "Marquette Park"),
        venue("jackson_park", "Jackson Park", primary=False),
    ]
    monkeypatch.setattr(data, "coverage", lambda: venues)
    calls = []

    def fetch(release, keys, year, season, day_type):
        calls.append((release, keys, year, season, day_type))
        return [], [], [], []

    monkeypatch.setattr(data, "comparison", fetch)
    app = AppTest.from_file(DASHBOARD)
    app.session_state["dashboard_page"] = "Compare"
    app.run()
    assert not app.exception
    assert "No matched dates" in app.info[0].value
    assert app.selectbox[0].options == ["All years", *map(str, range(1990, 2027))]
    assert app.selectbox[2].options == [
        "All days",
        "Monday",
        "Tuesday",
        "Wednesday",
        "Thursday",
        "Friday",
        "Saturday",
        "Sunday",
        "Weekday",
        "Weekend",
    ]
    app.selectbox[0].set_value(1990).run()
    assert "No matched park dates in 1990" in app.info[0].value
    app.selectbox[0].set_value(2026).run()
    app.selectbox[1].set_value("Fall").run()
    assert calls[-1][2:4] == (2026, "Fall")
    app.selectbox[2].set_value("Monday").run()
    assert calls[-1][-1] == "Monday"
    app.multiselect[0].set_value(["jackson_park"]).run()
    assert "Jackson Park (Coverage gap)" in app.info[0].value
    assert not app.exception
    app.multiselect[0].set_value([]).run()
    assert "Choose at least one park" in app.info[0].value


def test_snowflake_failure_and_methods_without_connection(monkeypatch):
    def fail():
        raise data.DataUnavailable("synthetic connection failure")

    monkeypatch.setattr(data, "coverage", fail)
    app = AppTest.from_file(DASHBOARD)
    app.session_state["dashboard_page"] = "Compare"
    app.run()
    assert not app.exception
    assert "Snowflake data could not be loaded" in app.error[0].value
    assert "synthetic connection failure" not in app.error[0].value
    app.radio[0].set_value("Methods").run()
    assert not app.error and not app.exception


def test_shared_monitor_collapses_only_the_drawing():
    raw = [
        {
            "venue_key": key,
            "series_representative": "garfield_park",
            "session_window": window,
            "season": "All",
            "mean_pm25_ug_m3": 8.87,
        }
        for key in ("garfield_park", "douglass_park")
        for window in ("morning", "afternoon")
    ]
    selected = charts.display_series(raw, {"garfield_park": "Garfield / Douglass"})
    assert len(raw) == 4 and len(selected) == 2
    assert {r["label"] for r in selected} == {"Garfield / Douglass"}
    assert {r["session_window"] for r in selected} == {"morning", "afternoon"}


def test_comparison_bars_show_concentration_on_vertical_axis():
    rows = [
        {
            "label": "Portage Park",
            "session_window": window,
            "mean_pm25_ug_m3": value,
            "paired_days": 411,
            "observation_hours": 1232,
        }
        for window, value in (("morning", 10.16), ("afternoon", 9.16))
    ]
    figure = charts.comparison(rows)
    assert figure.layout.yaxis.title.text == "Mean PM2.5 (µg/m³)"
    assert figure.layout.yaxis.range[0] == 0
    assert [bar.type for bar in figure.data] == ["bar", "bar"]
    assert [list(bar.y) for bar in figure.data] == [[10.16], [9.16]]


def test_stale_and_missing_source_values_remain_distinct_on_map():
    rows = [
        {
            "sensor_id": 123,
            "latitude": 41.8,
            "longitude": -87.7,
            "pm25_display_ug_m3": 5.0,
            "freshness_status": status,
            "observed_hour_utc": datetime(2026, 12, 5, 20, tzinfo=UTC),
        }
        for status in ("fresh", "stale")
    ]
    rows.append(dict(rows[0], sensor_id=345, pm25_display_ug_m3=None))
    traces = charts.observation_map(rows, [], "PurpleAir", None).data
    assert len(traces[0].lat) == 1
    assert len(traces[1].lat) == 2
    assert traces[1].customdata[1][0] == "No usable value"


def test_episode_selection_keeps_shared_monitor_once_and_respects_start_date():
    shared = {
        "venue_keys": '["douglass_park", "garfield_park"]',
        "start_local_date": date(2025, 12, 6),
        "observed_hours": 2,
    }
    picks = data.select_episodes(
        [shared], ("douglass_park", "garfield_park"), 2025, "Winter", "Weekend"
    )
    assert picks == [shared]
    assert not data.select_episodes(
        [shared], ("douglass_park",), 2025, "Winter", "Weekday"
    )
    assert data.select_episodes(
        [shared], ("douglass_park",), 2025, "Winter", "Saturday"
    ) == [shared]
    assert not data.select_episodes(
        [shared], ("douglass_park",), 2025, "Winter", "Sunday"
    )
