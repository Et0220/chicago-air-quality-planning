"""Visitor recommendations and shared answer copy for the park chooser."""

from datetime import timedelta
from html import escape

import streamlit as st

from app.data import local_time
from warehouse.mcp_tools import recommend_park
from warehouse.recommendations import WEEKDAYS, chicago_today

SLOTS = {
    "morning": ("morning, 6–9 AM", "早晨 06:00–09:00"),
    "afternoon": ("afternoon, 4–7 PM", "下午 16:00–19:00"),
}
SEASON_ZH = {
    "All": "全年",
    "Winter": "冬季",
    "Spring": "春季",
    "Summer": "夏季",
    "Fall": "秋季",
}
DAY_ZH = {
    "All": "",
    "Weekday": "工作日",
    "Weekend": "周末",
    **{day: f"周{zh}" for day, zh in zip(WEEKDAYS, "一二三四五六日", strict=True)},
}


def present(result, chinese=False):
    """Give the recommendation first, followed by its time and coverage."""
    live = result["mode"] == "current"
    if result["status"] != "ranked":
        if live:
            return (
                (
                    "当前无法可靠排名",
                    "至少需要两个独立监测点在同一小时提供有效且新鲜的读数。",
                )
                if chinese
                else (
                    "No reliable current ranking",
                    "A ranking needs fresh readings from at least two separate "
                    "monitors in the same hour.",
                )
            )
        return (
            ("此范围内没有历史推荐", "选择纳入历史比较的公园，或改查其他时段。")
            if chinese
            else (
                "No historical recommendation for this selection",
                "Try another time window or a park covered by the historical study.",
            )
        )

    best = result["leaders"]
    separator = "、" if chinese else " / "
    precision = 0 if result["unit"] == "AQI" else 2
    value = f"{best[0]['value']:.{precision}f} {result['unit']}"
    parks, monitors = result["compared_parks"], result["compared_monitors"]
    if live:
        names = separator.join(row["venue_name"] for row in best)
        hour = local_time(result["observed_hour_utc"])
        total = result["eligible_parks"]
        tied = (
            "并列 · "
            if len(best) > 1 and chinese
            else "Tie · "
            if len(best) > 1
            else ""
        )
        shared = len({row["monitor"] for row in best}) < len(best)
        note = (
            f"{value} · {result['source']} · {hour}。"
            f"此次比较覆盖 {total} 个候选公园中的 {parks} 个，"
            f"使用 {monitors} 个独立监测点。"
            if chinese
            else f"{value} · {result['source']} · {hour}. "
            f"Compared {parks} of {total} parks using {monitors} separate monitors."
        )
        if shared:
            note += (
                "部分并列公园对应同一个监测点。"
                if chinese
                else " Some tied parks use the same monitor."
            )
        return tied + names, note

    by_window = {}
    for row in best:
        by_window.setdefault(row["session_window"], []).append(row["venue_name"])
    entries = [
        f"{separator.join(names)} · {SLOTS[window][int(chinese)]}"
        for window, names in by_window.items()
    ]
    basis = result["basis"]
    date_label = f"{basis['target_date']} · " if basis.get("target_date") else ""
    year_label = f"{basis['calendar_year']} · " if basis.get("calendar_year") else ""
    days = result["paired_days"]
    if chinese:
        scope = SEASON_ZH[basis["season"]] + DAY_ZH[basis["day_type"]]
        note = (
            f"{year_label}{date_label}{scope} · 历史均值 {value}。"
            f"根据 {days} 个共同日期、{parks} 个公园的 EPA PM2.5 记录。"
            "这是历史参考，出发前请查看最新空气质量。"
        )
    else:
        scope = (
            " ".join(s for s in (basis["season"], basis["day_type"]) if s != "All")
            or "All dates"
        )
        note = (
            f"{year_label}{date_label}{scope} · Historical mean {value}. "
            f"EPA PM2.5 records cover {days} shared dates and {parks} parks. "
            "Use this as a planning guide. Check current conditions before leaving."
        )
    return " · ".join(entries), note


@st.cache_data(ttl=60, max_entries=2, show_spinner=False)
def current():
    return recommend_park()


@st.cache_data(ttl=300, max_entries=16, show_spinner=False)
def planning(target):
    return recommend_park(mode="historical", target_date=target)


def show(loader, *args):
    try:
        title, detail = present(loader(*args))
    except RuntimeError, OSError, KeyError:
        st.warning("Data is temporarily unavailable. Try refreshing in a moment.")
        return
    st.html(
        f'<div class="visit-choice"><h3>{escape(title)}</h3>'
        f"<p>{escape(detail)}</p></div>"
    )


def page():
    st.header("Plan a park visit")
    st.caption("Choose a park with lower measured PM2.5 in the Chicago study area.")
    now, future = st.columns(2, gap="medium")
    with now, st.container(border=True):
        st.subheader("Go now")
        with st.spinner("Checking the latest readings…"):
            show(current)
        st.caption("Readings represent nearby monitors.")
        if st.button("Refresh current readings"):
            current.clear()
            st.rerun()
    with future, st.container(border=True):
        st.subheader("Plan ahead")
        today = chicago_today()
        target = st.date_input(
            "Visit date (Chicago time)",
            value=today + timedelta(days=1),
            min_value=today,
        )
        if target is not None:
            with st.spinner("Checking similar historical days…"):
                show(planning, target)
        st.caption("Historical guidance for the selected season and day type.")
        st.link_button(
            "Chicago-area AirNow forecast",
            "https://www.airnow.gov/?city=Chicago&state=IL&country=USA",
        )
