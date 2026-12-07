"""Chicago Air Planner. Run with python -m streamlit run app/dashboard.py."""

import json
from collections import defaultdict
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

from app import charts, data
from warehouse.recommendations import WEEKDAYS

APP = Path(__file__).resolve().parent
PLOT_CONFIG = {"displayModeBar": False, "responsive": True}
STATUS = {
    "primary": "Primary",
    "exploratory": "Exploratory",
    "coverage_gap_distance": "Coverage gap",
    "no_eligible_source": "No eligible source",
}


def label_status(value):
    return STATUS.get(value, value.replace("_", " ").capitalize())


def number(value, suffix="", digits=2):
    return f"{float(value):,.{digits}f}{suffix}" if value is not None else "—"


def card(label, value, detail):
    st.html(
        '<div class="field-card">'
        f'<div class="label">{escape(label)}</div>'
        f'<div class="value">{escape(str(value))}</div>'
        f'<div class="detail">{escape(detail)}</div></div>'
    )


def section(title, description):
    st.html(
        f'<div class="field-section"><h2>{escape(title)}</h2>'
        f"<p>{escape(description)}</p></div>"
    )


def release_note(row):
    return f"{row['first_shared_date']:%b %d, %Y} – {row['last_shared_date']:%b %d, %Y}"


def show_table(rows, numeric=None):
    if not rows:
        return
    config = {
        col: st.column_config.NumberColumn(format=fmt)
        for col, fmt in (numeric or {}).items()
    }
    return st.dataframe(
        pd.DataFrame(rows), hide_index=True, width="stretch", column_config=config
    )


def category_names(venues):
    labels = defaultdict(list)
    for row in venues:
        if row["series_representative"]:
            labels[row["series_representative"]].append(row["venue_name"])
    return {key: " / ".join(sorted(values)) for key, values in labels.items()}


def comparison_page(venues):
    section(
        "Compare places and times",
        "Explore the same dates and hours at each EPA monitor.",
    )
    overall = [r for r in venues if r["in_historical_comparison"]]
    if not overall:
        st.info("No historical release is available.")
        return
    by_key = {r["venue_key"]: r for r in venues}
    first, last = overall[0]["first_shared_date"], overall[0]["last_shared_date"]
    years = [None, *range(1990, 2027)]
    defaults = [
        key
        for key in ("portage_park", "marquette_park")
        if key in {r["venue_key"] for r in overall}
    ]
    with st.container(border=True):
        places, year_col, season_col, day_col = st.columns([3, 1, 1, 1.2])
        keys = places.multiselect(
            "Parks",
            list(by_key),
            default=defaults or [overall[0]["venue_key"]],
            format_func=lambda key: by_key[key]["venue_name"],
            placeholder="Choose parks",
        )
        year = year_col.selectbox(
            "Year", years, format_func=lambda y: str(y or "All years")
        )
        season = season_col.selectbox("Season", ["All", *charts.SEASONS])
        day_type = day_col.selectbox(
            "Day of week",
            ["All", *WEEKDAYS, "Weekday", "Weekend"],
            format_func=lambda day: "All days" if day == "All" else day,
        )
    if not keys:
        st.info("Choose at least one park to see its historical coverage.")
        return
    selected = [by_key[key] for key in keys]
    missing = [r for r in selected if not r["in_historical_comparison"]]
    if missing:
        st.info(
            "Outside this historical comparison · "
            + ", ".join(
                f"{r['venue_name']} ({label_status(r['historical_status'])})"
                for r in missing
            )
            + ". See Data quality for the mapping distances."
        )
    chosen = tuple(
        sorted(r["venue_key"] for r in selected if r["in_historical_comparison"])
    )
    if not chosen:
        return
    if year is not None and not first.year <= year <= last.year:
        st.info(
            f"No matched park dates in {year}. The current five-park study covers "
            f"{release_note(overall[0])}."
        )
        return
    with st.spinner("Loading the matched historical results…"):
        windows, paired, distributions, episodes = data.comparison(
            overall[0]["release_id"], chosen, year, season, day_type
        )
    if not windows:
        st.info("No matched dates are available for this combination of filters.")
        return
    membership = category_names([by_key[key] for key in chosen])
    distinct = charts.display_series(windows, membership)
    lowest = min(distinct, key=lambda row: row["mean_pm25_ug_m3"])
    best_window = charts.WINDOWS[lowest["session_window"]]
    a, b, c = st.columns(3)
    with a:
        card(
            "Shared Chicago dates",
            str(lowest["paired_days"]),
            f"{lowest['first_date']:%b %d, %Y} – {lowest['last_date']:%b %d, %Y}",
        )
    with b:
        card(
            "Lowest session mean",
            number(lowest["mean_pm25_ug_m3"], " µg/m³"),
            f"{lowest['label']} · {best_window}",
        )
    with c:
        card(
            "Monitor series",
            str(len(membership)),
            f"{len(chosen)} park locations in this comparison",
        )
    with st.container(border=True):
        st.subheader("Morning and afternoon PM2.5")
        st.caption(
            "Lower bars mean lower average PM2.5. "
            "Morning 6–9 AM · Afternoon 4–7 PM · Chicago time"
        )
        st.plotly_chart(
            charts.comparison(distinct), theme=None, width="stretch", config=PLOT_CONFIG
        )
        if any(r["shared_monitor"] for r in windows):
            st.caption(
                "Garfield Park and Douglass Park share Liberty School. When both "
                "are selected the chart draws one series. "
                "The table retains each distance."
            )
    details, seasons, events = st.tabs(
        ["Paired details", "Seasonal distribution", "Elevated episodes"]
    )
    with details:
        stats = {(r["venue_key"], r["session_window"]): r for r in windows}
        table = [
            {
                "Park": r["venue_name"],
                "Morning": float(stats[r["venue_key"], "morning"]["mean_pm25_ug_m3"]),
                "Afternoon": float(
                    stats[r["venue_key"], "afternoon"]["mean_pm25_ug_m3"]
                ),
                "PM minus AM": float(r["mean_diff_ug_m3"]),
                "Afternoons lower": f"{r['days_lower']}/{r['paired_days']}",
                "Distance (km)": float(r["epa_distance_km"]),
                "Monitoring": "Shared" if r["shared_monitor"] else "Primary",
            }
            for r in paired
        ]
        show_table(
            table,
            {
                k: "%.2f"
                for k in ("Morning", "Afternoon", "PM minus AM", "Distance (km)")
            },
        )
        st.caption("Means and paired differences are in µg/m³.")
    with seasons:
        if distributions:
            st.plotly_chart(
                charts.seasonal(charts.display_series(distributions, membership)),
                width="stretch",
                theme=None,
                config=PLOT_CONFIG,
            )
            st.caption(
                "Each box spans the 25th to 75th percentiles of daily session means. "
                "Whiskers show the 10th and 90th percentiles. "
                "Filled boxes show afternoon."
            )
        else:
            st.info("Seasonal distributions are unavailable for this selection.")
    with events:
        episode_summary = [
            {
                "Monitoring series": label,
                "Episodes": sum(e["series_representative"] == rep for e in episodes),
                "Observed elevated hours": sum(
                    int(e["observed_hours"])
                    for e in episodes
                    if e["series_representative"] == rep
                ),
            }
            for rep, label in membership.items()
        ]
        show_table(episode_summary)
        st.caption(
            "Consecutive hours above 35 µg/m³ across the full day. Filters apply "
            "to the Chicago start date of each episode. Shared monitors count once."
        )


def live_page(venues):
    section(
        "Live conditions",
        "Explore the latest warehouse observations near the park sites.",
    )
    place_col, source_col, button_col = st.columns(
        [1.5, 1.6, 1], vertical_alignment="bottom"
    )
    place = place_col.selectbox(
        "Map focus",
        [None, *venues],
        format_func=lambda r: r["venue_name"] if r else "Chicago area",
    )
    source = source_col.selectbox("Observation layer", ["PurpleAir", "AirNow"])
    button_col.button("Refresh readings", on_click=data.live.clear, width="stretch")
    with st.spinner("Checking the latest Snowflake hours…"):
        sensors, sites, retrieved = data.live()
    st.caption(
        f"Queried at {retrieved.astimezone(data.CHICAGO):%I:%M:%S %p %Z} "
        "· Observation timestamps appear on the map and in the table."
    )
    readings = sensors if source == "PurpleAir" else sites
    value_key = (
        "pm25_display_ug_m3" if source == "PurpleAir" else "preliminary_nowcast_aqi"
    )
    value_title = (
        "Corrected PM2.5 (µg/m³)"
        if source == "PurpleAir"
        else "Preliminary NowCast AQI"
    )
    id_key = "sensor_id" if source == "PurpleAir" else "airnow_site_id"
    distance_key = (
        "purpleair_distance_km" if source == "PurpleAir" else "airnow_distance_km"
    )
    park_id_key = "purpleair_sensor_id" if source == "PurpleAir" else "airnow_site_id"
    focus = next(
        (r for r in readings if place and r[id_key] == place[park_id_key]), None
    )
    if place:
        with st.container(border=True):
            st.markdown(f"**{place['venue_name']}**")
            if focus is not None:
                st.write(
                    f"{value_title} · {number(focus[value_key], digits=1)}"
                    f"  |  {number(place[distance_key], ' km')}"
                    f"  |  {label_status(focus['freshness_status'])}"
                )
                st.caption(
                    f"Observation hour · {data.local_time(focus['observed_hour_utc'])}"
                )
            else:
                st.caption(
                    "No current warehouse reading for the configured park assignment."
                )
    st.plotly_chart(
        charts.observation_map(readings, venues, source, place),
        theme=None,
        width="stretch",
        config=PLOT_CONFIG,
    )
    if not readings:
        st.info("No source rows are available in the serving view.")
    fresh = sum(
        r["freshness_status"] == "fresh" and r[value_key] is not None for r in readings
    )
    st.caption(
        f"{source} · {fresh} of {len(readings)} rows have a fresh value. "
        "The serving freshness limit is 120 minutes after the observation hour ends."
    )
    with st.expander(f"View {source} observations", expanded=True):
        table = [
            {
                "Monitor": str(r.get("site_name") or r[id_key]),
                value_title: float(r[value_key]) if r[value_key] is not None else None,
                "Chicago hour": data.local_time(r["observed_hour_utc"]),
                "Status": label_status(r["freshness_status"]),
            }
            for r in readings
        ]
        show_table(table, {value_title: "%.1f"})


def quality_page(venues):
    section(
        "Coverage and data quality",
        "See where the study has support and how sensors were checked.",
    )
    release = next((r for r in venues if r["in_historical_comparison"]), None)
    a, b, c = st.columns(3)
    with a:
        card("Reviewed park locations", len(venues), "S18 location and distance review")
    with b:
        card(
            "Primary historical coverage",
            sum(r["historical_status"] == "primary" for r in venues),
            "Qualified EPA monitor within 5 km",
        )
    with c:
        card(
            "Shared dates",
            release["shared_days"] if release else "—",
            release_note(release) if release else "Release unavailable",
        )
    st.subheader("Venue-to-monitor coverage")
    show_table(
        [
            {
                "Park": r["venue_name"],
                "Historical": label_status(r["historical_status"]),
                "Nearest EPA distance (km)": float(r["nearest_epa_distance_km"])
                if r["nearest_epa_distance_km"] is not None
                else None,
                "Historical comparison": "Included"
                if r["in_historical_comparison"]
                else "Outside cohort",
                "AirNow": label_status(r["airnow_status"]),
                "PurpleAir": label_status(r["purpleair_status"]),
            }
            for r in venues
        ],
        {"Nearest EPA distance (km)": "%.2f"},
    )
    st.subheader("PurpleAir correction check")
    evidence = json.loads((APP / "quality_evidence.json").read_text())
    st.write(
        f"The interim holdout used {evidence['reference_hours']} matched "
        f"reference-hours. MAE fell from {evidence['raw_mae']:.2f} to "
        f"{evidence['corrected_mae']:.2f} µg/m³ "
        f"after the EPA correction across {evidence['utc_hours']} UTC hours."
    )
    st.caption(
        "December 5, 2026 frozen S17 evaluation · nearby stations · preliminary AirNow"
    )


def methods_page():
    section(
        "Methods and sources",
        "Trace the displayed values to the measurements and study rules.",
    )
    st.markdown("""
### Historical comparison
The study joins EPA AirData hourly PM2.5 to the chosen monitor near each park.
The comparison requires at least two identical available hours at all four
monitor series in both Chicago session windows. Daily means receive equal weight.
Morning is 06:00–09:00. Afternoon is 16:00–19:00.

### Monitor coverage
Primary assignments are within 5 km and exploratory assignments are over 5 km
through 10 km. The selected locations represent park activity points. The hourly
PM2.5 threshold of 35 µg/m³ defines elevated observations for this study.
The displayed concentrations are measurements or estimates at nearby monitors.

### Recent observations
PurpleAir uses accepted sampled hours with the EPA CF1 correction. AirNow shows
its preliminary PM2.5 NowCast AQI separately. Source observation hours and
freshness travel with each reading.

### Sources
- [EPA AirData hourly archives](https://aqs.epa.gov/aqsweb/airdata/download_files.html)
- [AirNow Hourly AQ Obs documentation](https://docs.airnowapi.org/docs/HourlyAQObsFactSheet.pdf)
- [EPA PurpleAir methods](https://www.epa.gov/air-sensor-toolbox/technical-approaches-sensor-data-airnow-fire-and-smoke-map)
- [Chicago Park District facility data](https://data.cityofchicago.org/d/eix4-gf83)
""")


def main():
    st.set_page_config(page_title="Chicago Air Planner", page_icon="🌿", layout="wide")
    st.html(f"<style>{(APP / 'style.css').read_text()}</style>")
    st.html("""
      <div class="field-hero">
        <div class="field-kicker">
          <span class="field-dot"></span>Chicago park air quality
        </div>
        <h1>Chicago Air Planner</h1>
        <p>Pick a park for your next outdoor activity. Explore the readings
        and historical comparisons behind the recommendation.</p>
      </div>
    """)
    page = st.radio(
        "Navigation",
        ["Plan a visit", "Compare", "Live map", "Ask data", "Data quality", "Methods"],
        horizontal=True,
        label_visibility="collapsed",
        key="dashboard_page",
    )
    if page == "Plan a visit":
        from app.recommend import page as recommend_page

        recommend_page()
        return
    if page == "Methods":
        methods_page()
        return
    if page == "Ask data":
        from app.ask import page as ask_page

        ask_page()
        return
    try:
        venues = data.coverage()
        {
            "Compare": comparison_page,
            "Live map": live_page,
            "Data quality": quality_page,
        }[page](venues)
    except data.DataUnavailable:
        st.error("Snowflake data could not be loaded. Retry the query or open Methods.")
        if st.button("Retry"):
            data.coverage.clear()
            data.comparison.clear()
            data.live.clear()
            st.rerun()


if __name__ == "__main__":
    main()
