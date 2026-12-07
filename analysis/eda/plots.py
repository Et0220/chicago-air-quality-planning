"""Presentation-ready plots from the frozen EDA aggregates."""

import math
import os
from collections import Counter, defaultdict
from statistics import median
from zoneinfo import ZoneInfo

from analysis.calibration import ROOT, utc
from analysis.eda.study import HISTOGRAM, airnow_counts

TEAL = "#146e65"
BLUE = "#325c8d"
GOLD = "#ad6831"
INK = "#203544"
GREY = "#dbe2e5"
PARAMETER = {
    "42101": "CO",
    "42401": "SO₂",
    "42602": "NO₂",
    "44201": "Ozone",
    "81102": "PM10",
    "88101": "PM2.5 FRM/FEM",
    "88502": "PM2.5 non-FRM/FEM",
    "14129": "Lead",
}


def parameter_label(code):
    return PARAMETER.get(code, code)


def save(fig, output, name, plt):
    fig.savefig(output / (name + ".png"), dpi=160, facecolor="white")
    plt.close(fig)


def epa(bundle, output, plt, log_norm):
    annual = Counter()
    total = []
    for r in bundle["epa"]:
        if r["archive_year"] is None:
            total.append(r)
        else:
            annual[r["archive_year"]] += r["row_count"]

    fig, (trend, bins) = plt.subplots(
        2, 1, figsize=(10, 7.9), layout="constrained", height_ratios=(1, 1.6)
    )
    years = sorted(annual)
    trend.bar(
        years,
        [annual[y] / 1e6 for y in years],
        color=[GOLD if y == 2026 else TEAL for y in years],
        width=0.76,
    )
    trend.set(title="National EPA hourly archive", ylabel="Observations (millions)")
    trend.set_xticks([1990, 1995, 2000, 2005, 2010, 2015, 2020, 2026])
    trend.annotate(
        "Partial 2026 archive",
        (2026, annual[2026] / 1e6),
        xytext=(-12, 22),
        textcoords="offset points",
        ha="right",
        color=INK,
        bbox=dict(boxstyle="round,pad=.25", fc="white", ec=GREY),
        arrowprops=dict(arrowstyle="-", color=GOLD, linewidth=1),
    )
    trend.grid(axis="y", alpha=0.18)

    labels = [
        f"{parameter_label(r['parameter_code'])}  ({r['unit'] or 'unknown'})"
        for r in total
    ]
    shares = [
        [max(1e-5, 100 * (r[k] or 0) / r["row_count"]) for k in HISTOGRAM]
        for r in total
    ]
    palette = plt.colormaps["YlGnBu"].copy()
    palette.set_under("#f6f8f8")
    heat = bins.imshow(
        shares, norm=log_norm(vmin=0.01, vmax=100), cmap=palette, aspect="auto"
    )
    bins.set_xticks(
        range(len(HISTOGRAM)),
        [
            "<0",
            "0",
            "0–0.1",
            "0.1–1",
            "1–10",
            "10–100",
            "100–1,000",
            "≥1,000",
        ],
    )
    bins.set_yticks(range(len(labels)), labels)
    bins.set(
        title="Distribution of standardized measurements",
        xlabel="Concentration bin in each row's unit",
    )
    fig.colorbar(
        heat, ax=bins, label="Share of observations (%)", shrink=0.82, extend="min"
    )
    save(fig, output, "epa_archive", plt)


def chicago(bundle, output, plt):
    by_year = defaultdict(list)
    for r in bundle["chicago"]:
        if r["season"] is None:
            by_year[r["parameter_code"], r["local_year"]].append(r)
    fig, (coverage, span) = plt.subplots(
        2, 1, figsize=(10, 6.2), sharex=True, layout="constrained"
    )
    for code, color in (("88101", TEAL), ("88502", BLUE)):
        series = sorted((y, g) for (p, y), g in by_year.items() if p == code)
        ys = [year for year, _ in series]
        coverage.plot(
            ys,
            [sum(r["eligible_hours"] > 0 for r in group) for _, group in series],
            "o-",
            ms=4,
            color=color,
            label=f"{parameter_label(code)} ({code})",
        )
        valid = [
            (
                year,
                [
                    100 * r["observed_hours"] / r["span_hours"]
                    for r in group
                    if r["span_hours"]
                ],
            )
            for year, group in series
        ]
        span.plot(
            [year for year, values in valid if values],
            [median(values) for _, values in valid if values],
            "o-",
            ms=4,
            color=color,
        )
    coverage.set(
        title="Chicago-area EPA PM2.5 monitor coverage",
        ylabel="Eligible monitor series",
    )
    coverage.legend(frameon=False, loc="upper left")
    span.set(
        ylabel="Median observed span (%)", xlabel="Chicago calendar year", ylim=(0, 104)
    )
    for axis in (coverage, span):
        axis.grid(axis="y", alpha=0.2)
    save(fig, output, "chicago_coverage", plt)


def live(bundle, output, plt, dates):
    grouped = defaultdict(list)
    for r in bundle["live"]["pa_hours"]:
        grouped[r["observed_hour_utc"]].append(r)
    timestamps = sorted(grouped)
    zone = ZoneInfo("America/Chicago")
    hours = [utc(t).astimezone(zone) for t in timestamps]
    fig, (pa, air) = plt.subplots(2, 1, figsize=(10, 7.4), layout="constrained")
    pa.axhline(
        len(bundle["campaign"]["sensor_ids"]),
        color="#a6abad",
        linestyle="--",
        label="Campaign roster",
    )
    pa.plot(
        hours,
        [sum(r["report_count"] > 0 for r in grouped[t]) for t in timestamps],
        color=BLUE,
        label="Reported",
    )
    pa.plot(
        hours,
        [sum(r["is_eligible"] for r in grouped[t]) for t in timestamps],
        color=TEAL,
        marker=".",
        label="Passed hourly QC",
    )
    pa.set(
        title="PurpleAir campaign coverage by closed hour",
        ylabel="Sensors",
        xlabel="Chicago local time",
        ylim=(0, 22),
    )
    pa.xaxis.set_major_locator(dates.AutoDateLocator(tz=zone, maxticks=7))
    pa.xaxis.set_major_formatter(dates.DateFormatter("%b %d\n%H:%M", tz=zone))
    pa.legend(ncols=3, frameon=False, loc="lower left")
    pa.grid(axis="y", alpha=0.18)

    by_pollutant = airnow_counts(bundle["live"]["air_profile"])
    labels = list(by_pollutant)
    left = [0.0] * len(labels)
    for key, title, color in (
        ("usable_concentration", "Usable concentration", TEAL),
        ("aqi_only", "AQI only", GOLD),
        ("blank", "Blank slot", GREY),
        ("other", "Other unavailable", BLUE),
    ):
        values = []
        for label in labels:
            counts = by_pollutant[label]
            total = counts["station_hours"]
            other = (
                total
                - counts["usable_concentration"]
                - counts["aqi_only"]
                - counts["blank"]
            )
            values.append(100 * (other if key == "other" else counts[key]) / total)
        air.barh(labels, values, left=left, color=color, label=title)
        left = [base + width for base, width in zip(left, values, strict=True)]
    air.invert_yaxis()
    air.set(
        title="AirNow Chicago-area Silver station-hours",
        xlim=(0, 100),
        xlabel="Share of station-hour slots (%)",
    )
    air.legend(ncols=2, frameon=False, loc="lower center", bbox_to_anchor=(0.5, -0.37))
    save(fig, output, "live_quality", plt)


def venues(bundle, output, plt):
    parks = {r["venue_key"]: r for r in bundle["venue_locations"]}
    fig, axes = plt.subplots(
        1, 2, figsize=(11, 6), sharex=True, sharey=True, layout="constrained"
    )
    for ax, source, name in zip(
        axes,
        ("purpleair", "airnow"),
        ("PurpleAir sensors", "AirNow stations"),
        strict=True,
    ):
        mapped = [
            r
            for r in bundle["venue_mappings"]
            if r["source"] == source
            and r["assigned_id"]
            and r["latitude"]
            and r["longitude"]
        ]
        points = {}
        for row in mapped:
            park = parks[row["venue_key"]]
            x, y = float(row["longitude"]), float(row["latitude"])
            points[row["assigned_id"]] = x, y
            ax.plot(
                [float(park["longitude"]), x],
                [float(park["latitude"]), y],
                color=GREY,
                linewidth=1.3,
                zorder=1,
            )
        ax.scatter(
            [float(p["longitude"]) for p in parks.values()],
            [float(p["latitude"]) for p in parks.values()],
            color=TEAL,
            s=28,
            label="Park activity point",
            zorder=3,
        )
        if points:
            x, y = zip(*points.values(), strict=True)
            ax.scatter(
                x, y, color=GOLD, marker="D", s=28, label="Assigned monitor", zorder=3
            )
        ax.set(title=name, xlabel="Longitude", aspect=1 / math.cos(math.radians(41.88)))
        ax.grid(alpha=0.13)
    axes[0].set_ylabel("Latitude")
    fig.suptitle("Park-to-monitor assignments from the frozen venue mapping")
    fig.legend(
        *axes[0].get_legend_handles_labels(), loc="outside lower center", ncols=2
    )
    save(fig, output, "venue_assignments", plt)


def plot_all(bundle, output):
    os.environ.setdefault("MPLCONFIGDIR", str(ROOT / "tmp/matplotlib"))
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.dates as dates
    import matplotlib.pyplot as plt
    from matplotlib.colors import LogNorm

    plt.rcParams.update(
        {
            "text.color": INK,
            "axes.labelcolor": INK,
            "axes.titlecolor": INK,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "font.size": 10,
        }
    )
    epa(bundle, output, plt, LogNorm)
    chicago(bundle, output, plt)
    live(bundle, output, plt, dates)
    venues(bundle, output, plt)
