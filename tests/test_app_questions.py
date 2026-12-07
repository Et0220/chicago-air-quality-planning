import asyncio
from datetime import date

import pytest

pytest.importorskip("streamlit")
pytest.importorskip("mcp")

from app.ask import call_tool
from app.questions import plan_question
from warehouse.recommendations import current_choice, planning_scope


def test_morning_pm25_mentions_do_not_switch_to_afternoon():
    question = plan_question("Portage Park morning PM2.5 in spring 2025 on weekdays")
    assert question.tool == "compare_venues"
    assert question.args == {
        "venue_keys": ["portage_park"],
        "window": "morning",
        "year": 2025,
        "season": "Spring",
        "day_type": "Weekday",
    }


def test_individual_days_in_english_and_chinese():
    monday = plan_question("Portage Park morning PM2.5 on Mondays in 2025")
    sunday = plan_question("Marquette Park 星期天的下午 PM2.5")
    assert monday.args["day_type"] == "Monday" and sunday.args["day_type"] == "Sunday"


def test_chinese_ranking_shared_monitor_and_episodes():
    ranking = plan_question("五个公园里哪个公园下午 PM2.5 均值最低？")
    assert ranking.lowest and ranking.chinese and ranking.args["window"] == "afternoon"
    shared = plan_question("Garfield Park 和 Douglass Park 共用哪个监测站？")
    assert shared.tool == "coverage"
    assert shared.args["venue_keys"] == ["garfield_park", "douglass_park"]
    assert plan_question("统计2025年Douglass Park偏高事件").args["years"] == [2025]


@pytest.mark.parametrize(
    "text",
    [
        "Navy Pier 当前 AQI",
        "Portage Park 2027-02-30 的 PM2.5",
        "Portage Park 的 2025-07-04 下午 PM2.5",
        "Portage Park 2025 和 2026 年下午 PM2.5 比较",
        "Marquette Park episode count above 45",
        "DELETE FROM COVERAGE",
    ],
)
def test_unsupported_request_cannot_silently_query_the_wrong_scope(text):
    with pytest.raises(ValueError):
        plan_question(text)


def test_chat_bridge_does_not_expose_ad_hoc_sql():
    with pytest.raises(ValueError, match="unavailable"):
        asyncio.run(call_tool("run_sql", {"sql": "SELECT * FROM coverage"}))


def test_customer_question_routes_to_live_ranking():
    live = plan_question("Which park currently has the best air condition?")
    assert live.tool == "recommend_park" and live.args == {"metric": "auto"}
    aqi = plan_question("Portage or Marquette, which has the lowest AQI right now?")
    assert aqi.args == {
        "venue_keys": ["portage_park", "marquette_park"],
        "metric": "aqi",
    }
    zh = plan_question("现在哪个公园空气最好？")
    assert zh.tool == "recommend_park" and zh.chinese


def test_planning_uses_chicago_date_and_matching_day_type(monkeypatch):
    monkeypatch.setattr("app.questions.chicago_today", lambda: date(2026, 12, 5))
    plan = plan_question("明天下午去哪个公园空气最好？")
    assert plan.args == {
        "mode": "historical",
        "target_date": "2026-12-06",
        "window": "afternoon",
    }
    assert planning_scope(date.fromisoformat(plan.args["target_date"])) == (
        "Winter",
        "Weekend",
    )
    next_weekend = plan_question("Which park has better air next weekend?")
    assert next_weekend.args["target_date"] == "2026-12-12"
    best_time = plan_question("When is the best time to visit Portage Park?")
    assert best_time.args["mode"] == "historical" and best_time.args["window"] == "both"


def sensor(key, monitor, hour, value, freshness="fresh"):
    return {
        "venue_key": key,
        "venue_name": key,
        "purpleair_sensor_id": monitor,
        "purpleair_hour_utc": f"2026-12-05T{hour:02d}:00:00+00:00",
        "purpleair_corrected_pm25_ug_m3": value,
        "purpleair_freshness": freshness,
    }


def test_live_ranking_rejects_stale_and_mixed_hour_and_discloses_ties():
    shared_park = sensor("A", 1, 18, 5)
    shared_park2 = sensor("B", 1, 18, 5)
    other_park = sensor("C", 2, 18, 10)
    rows = [
        shared_park,
        shared_park2,
        other_park,
        sensor("Newer", 3, 19, 1),
        sensor("Stale", 4, 18, 0, freshness="stale"),
    ]
    assert current_choice(rows[:2], "auto")["status"] == "insufficient_coverage"
    assert current_choice(rows, "aqi")["status"] == "insufficient_coverage"
    best = current_choice(rows, "auto")
    assert best["compared_parks"] == 3 and best["compared_monitors"] == 2
    assert [r["venue_key"] for r in best["leaders"]] == ["A", "B"]
