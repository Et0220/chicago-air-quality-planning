"""Figures for historical session comparisons and live observations."""

import plotly.graph_objects as go

from app.data import local_time

INK = "#202e2a"
MUTED = "#52655a"
MINT = "#1b775d"
SUN = "#a95a2a"
GRID = "#e1e8e1"
WINDOWS = {"morning": "Morning", "afternoon": "Afternoon"}
SEASONS = ("Winter", "Spring", "Summer", "Fall")
PALETTE = (MINT, "#a95a2a", "#326385", "#784e75", "#575f30")


def display_series(rows, membership):
    """Use one drawing per monitor when both of its venues are selected."""
    shown = {}
    for row in rows:
        rep = row["series_representative"]
        key = (rep, row["session_window"], row["season"])
        shown.setdefault(key, dict(row, label=membership[rep]))
    return list(shown.values())


def comparison(rows):
    fig = go.Figure()
    labels = list(dict.fromkeys(r["label"] for r in rows))
    for (w, title), color in zip(WINDOWS.items(), (SUN, MINT), strict=True):
        subset = [r for r in rows if r["session_window"] == w]
        fig.add_trace(
            go.Bar(
                x=[r["label"] for r in subset],
                y=[float(r["mean_pm25_ug_m3"]) for r in subset],
                name=title,
                textposition="outside",
                texttemplate="%{y:.2f}",
                textfont=dict(color=INK, size=12),
                constraintext="none",
                cliponaxis=False,
                marker_color=color,
                customdata=[[r["paired_days"], r["observation_hours"]] for r in subset],
                hovertemplate=(
                    "%{x}<br>Mean %{y:.2f} µg/m³"
                    "<br>%{customdata[0]} shared dates"
                    "<br>%{customdata[1]} observed hours<extra>%{fullData.name}</extra>"
                ),
            )
        )
    points = [float(r["mean_pm25_ug_m3"]) for r in rows]
    fig.update_layout(
        barmode="group",
        bargap=0.32,
        bargroupgap=0.10,
        barcornerradius=5,
        height=365,
        margin=dict(l=6, r=12, t=40, b=16),
        xaxis=dict(
            categoryorder="array",
            categoryarray=labels,
            tickmode="array",
            tickvals=labels,
            ticktext=[
                label.replace(" Park", "").replace(" / ", "<br>+ ") for label in labels
            ],
            tickangle=0,
            tickfont=dict(size=11),
            automargin=True,
            fixedrange=True,
        ),
        yaxis=dict(
            title="Mean PM2.5 (µg/m³)",
            gridcolor=GRID,
            fixedrange=True,
            automargin=True,
            range=[0, max(1, max(points) * 1.20)],
            nticks=5,
        ),
    )
    return style(fig)


def seasonal(rows):
    fig = go.Figure()
    labels = list(dict.fromkeys(r["label"] for r in rows))
    for label, color in zip(labels, PALETTE, strict=False):
        for window, window_name in WINDOWS.items():
            subset = [
                r for r in rows if r["label"] == label and r["session_window"] == window
            ]
            if not subset:
                continue
            fig.add_trace(
                go.Box(
                    x=[r["season"] for r in subset],
                    lowerfence=[r["p10_pm25_ug_m3"] for r in subset],
                    q1=[r["p25_pm25_ug_m3"] for r in subset],
                    median=[r["median_pm25_ug_m3"] for r in subset],
                    q3=[r["p75_pm25_ug_m3"] for r in subset],
                    upperfence=[r["p90_pm25_ug_m3"] for r in subset],
                    name=f"{label} · {window_name}",
                    marker_color=color,
                    line=dict(color=color, width=2),
                    fillcolor="#ffffff" if window == "morning" else color,
                    boxpoints=False,
                )
            )
    fig.update_layout(
        boxmode="group",
        height=365,
        margin=dict(l=8, r=14, t=15, b=20),
        xaxis=dict(categoryorder="array", categoryarray=SEASONS, fixedrange=True),
        yaxis=dict(
            title="Daily session PM2.5 (µg/m³)", gridcolor=GRID, fixedrange=True
        ),
    )
    return style(fig)


def style(fig):
    fig.update_layout(
        template="plotly_white",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Arial, sans-serif", color=INK),
        legend=dict(orientation="h", x=0, y=1.12, font=dict(size=12)),
        hoverlabel=dict(bgcolor="#15392e", font_color="white"),
    )
    return fig


def observation_map(rows, venues, source, focus):
    if source == "PurpleAir":
        value_key, station, units, color = (
            "pm25_display_ug_m3",
            "sensor_id",
            "µg/m³",
            MINT,
        )
    else:
        value_key, station, units, color = (
            "preliminary_nowcast_aqi",
            "site_name",
            "AQI",
            "#326385",
        )
    fig = go.Figure()
    valid = [
        r for r in rows if r["latitude"] is not None and r["longitude"] is not None
    ]
    for healthy, label, paint in (
        (True, "Fresh", color),
        (False, "Stale / unavailable", "#768581"),
    ):
        subset = [
            r
            for r in valid
            if (r["freshness_status"] == "fresh" and r[value_key] is not None)
            == healthy
        ]
        if subset:
            fig.add_trace(
                go.Scattermap(
                    lat=[r["latitude"] for r in subset],
                    lon=[r["longitude"] for r in subset],
                    mode="markers",
                    name=label,
                    marker=dict(size=13 if healthy else 10, color=paint, opacity=0.9),
                    text=[str(r[station] or r.get("airnow_site_id")) for r in subset],
                    customdata=[
                        [
                            f"{float(r[value_key]):.1f} {units}"
                            if r[value_key] is not None
                            else "No usable value",
                            local_time(r["observed_hour_utc"]),
                        ]
                        for r in subset
                    ],
                    hovertemplate="%{text}<br>%{customdata[0]}<br>%{customdata[1]}<extra></extra>",
                )
            )
    fig.add_trace(
        go.Scattermap(
            lat=[r["latitude"] for r in venues],
            lon=[r["longitude"] for r in venues],
            mode="markers",
            name="Park activity point",
            marker=dict(
                size=[15 if v == focus else 8 for v in venues], color="#b9602c"
            ),
            text=[r["venue_name"] for r in venues],
            hovertemplate="%{text}<extra></extra>",
        )
    )
    center = (
        dict(lat=float(focus["latitude"]), lon=float(focus["longitude"]))
        if focus
        else {"lat": 41.88, "lon": -87.76}
    )
    style(fig)
    fig.update_layout(
        map=dict(style="carto-positron", center=center, zoom=9.3),
        height=485,
        margin=dict(l=0, r=0, t=28, b=0),
        legend=dict(y=1.055, x=0.02, bgcolor="rgba(255,255,255,0.95)"),
    )
    return fig
