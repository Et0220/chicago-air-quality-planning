"""Hour-of-day PM2.5 profile on the dates retained for the scheduling study.

Uses the hourly facts frozen in the scheduling snapshot, restricted to the same
shared local dates as the morning versus afternoon comparison and to one row per
distinct monitor series (a monitor shared by two parks counts once).
"""

import os
from collections import defaultdict
from statistics import fmean, median

from analysis.calibration import ROOT, csv_write

FIELDS = ("monitor_key", "venue_key", "season", "local_hour", "hours", "mean", "median")


def season_of(day):
    month = int(day[5:7])
    return (
        "Winter"
        if month in (12, 1, 2)
        else "Spring"
        if month in (3, 4, 5)
        else "Summer"
        if month in (6, 7, 8)
        else "Fall"
    )


def profile(hourly, retained_dates, representatives):
    """Rows of mean and median PM2.5 by monitor series, season and local hour."""
    cells = defaultdict(list)
    for r in hourly:
        if (
            r["venue_key"] not in representatives
            or r["local_date"] not in retained_dates
            or r["pm25"] is None
        ):
            continue
        for season in ("All", season_of(r["local_date"])):
            cells[(r["monitor_key"], r["venue_key"], season, r["local_hour"])].append(
                float(r["pm25"])
            )
    return [
        {
            "monitor_key": monitor,
            "venue_key": venue,
            "season": season,
            "local_hour": hour,
            "hours": len(values),
            "mean": fmean(values),
            "median": median(values),
        }
        for (monitor, venue, season, hour), values in sorted(cells.items())
    ]


def pooled(rows, season="All", stat="mean"):
    """Equal-weight average across monitor series for each local hour."""
    by_hour = defaultdict(list)
    for r in rows:
        if r["season"] == season:
            by_hour[r["local_hour"]].append(r[stat])
    return {h: fmean(v) for h, v in sorted(by_hour.items())}


def plot(rows, names, windows, output):
    os.environ.setdefault("MPLCONFIGDIR", str(ROOT / "tmp/matplotlib"))
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (left, right) = plt.subplots(
        1, 2, figsize=(11.5, 4.4), sharey=False, layout="constrained"
    )
    colors = ("#136f86", "#992d58", "#7a6c2f", "#4d6b3c")
    hours = list(range(24))
    for ax in (left, right):
        for label, (start, end) in windows.items():
            ax.axvspan(start - 0.5, end - 0.5, color="#d8d2c4", alpha=0.55, lw=0)
            ax.text(
                (start + end - 1) / 2,
                0.01,
                label,
                transform=ax.get_xaxis_transform(),
                ha="center",
                va="bottom",
                fontsize=9,
                color="#4c5b4f",
            )
        ax.set_xticks(range(0, 24, 3))
        ax.set_xlabel("Chicago local hour (start of hour)")
        ax.grid(axis="y", color="#e5e0d5", lw=0.8)
        ax.set_axisbelow(True)
    series = defaultdict(dict)
    for r in rows:
        if r["season"] == "All":
            series[r["venue_key"]][r["local_hour"]] = r["mean"]
    for color, (venue, values) in zip(colors, sorted(series.items()), strict=False):
        left.plot(
            hours,
            [values.get(h) for h in hours],
            color=color,
            lw=1.5,
            alpha=0.85,
            label=names.get(venue, venue),
        )
    median_all = pooled(rows, "All", "median")
    left.plot(
        hours,
        [median_all[h] for h in hours],
        color="#222222",
        lw=2,
        ls="--",
        label="Median, all series",
    )
    left.set_ylabel("PM2.5 (µg/m³)")
    left.set_title("Mean by monitor series; dashed is the median", fontsize=11)
    low, high = left.get_ylim()
    left.set_ylim(low - 0.07 * (high - low), high + 0.28 * (high - low))
    left.legend(fontsize=8, loc="upper left", ncol=2, frameon=False)
    palette = {
        "Winter": "#3a6ea5",
        "Spring": "#4d8b4d",
        "Summer": "#d08a1e",
        "Fall": "#a0432d",
    }
    for season, color in palette.items():
        by_hour = pooled(rows, season, "mean")
        if by_hour:
            right.plot(
                hours, [by_hour[h] for h in hours], color=color, lw=2, label=season
            )
    right.set_title("Mean across monitor series, by season", fontsize=11)
    low, high = right.get_ylim()
    right.set_ylim(low - 0.07 * (high - low), high + 0.16 * (high - low))
    right.legend(fontsize=8, loc="upper left", ncol=4, frameon=False)
    for suffix in ("png", "pdf"):
        fig.savefig(output / f"hourly_profile.{suffix}", dpi=160)
    plt.close(fig)


def build(hourly, daily, groups, venues, windows, output):
    """Write hourly_profile.csv, .png and .pdf; return rows and the maximum reading."""
    retained = {r["local_date"] for r in daily}
    representatives = {g["representative"] for g in groups}
    rows = profile(hourly, retained, representatives)
    csv_write(output / "hourly_profile.csv", rows)
    top = max(
        (
            r
            for r in hourly
            if r["venue_key"] in representatives
            and r["local_date"] in retained
            and r["pm25"] is not None
        ),
        key=lambda r: r["pm25"],
        default=None,
    )
    extreme = (
        None
        if top is None
        else {
            "local_date": top["local_date"],
            "local_hour": top["local_hour"],
            "pm25": float(top["pm25"]),
            "venue_key": top["venue_key"],
        }
    )
    if extreme:
        without = pooled(
            profile(hourly, retained - {extreme["local_date"]}, representatives),
            "All",
            "mean",
        )
        with_all = pooled(rows, "All", "mean")
        hour = extreme["local_hour"]
        extreme.update(
            mean_at_hour=with_all[hour],
            mean_at_hour_without=without[hour],
            peak_hour_without=max(without, key=without.get),
        )
    names = {v["venue_key"]: v["venue_name"] for v in venues}
    for g in groups:
        names[g["representative"]] = " / ".join(names[k] for k in g["venue_keys"])
    plot(rows, names, windows, output)
    return rows, extreme


def section_lines(rows, windows, link, extreme=None):
    """Markdown block for the findings report."""
    morning, afternoon = windows["morning"], windows["afternoon"]
    mean = pooled(rows, "All", "mean")
    if not mean:
        return []
    avg = lambda span: fmean(mean[h] for h in range(*span))  # noqa: E731
    median_all = pooled(rows, "All", "median")
    above = sum(mean[h] > median_all[h] for h in mean)
    peak_hour = max(mean, key=mean.get)
    trough_hour = min(mean, key=mean.get)
    text = (
        "Hourly means and medians on the same retained dates, one line per "
        "distinct monitor series, with the two class windows shaded. Averaged "
        f"across series, the morning window ({morning[0]:02d}:00–{morning[1]:02d}:00) "
        f"averages {avg(morning):.2f} µg/m³ and the afternoon window "
        f"({afternoon[0]:02d}:00–{afternoon[1]:02d}:00) {avg(afternoon):.2f} µg/m³. "
        f"The lowest hour is {trough_hour:02d}:00 ({mean[trough_hour]:.2f}) and the "
        f"highest is {peak_hour:02d}:00 ({mean[peak_hour]:.2f}). "
        f"The mean is above the median in {above} of {len(mean)} hours, so a few "
        "smoky hours pull the mean up."
    )
    if extreme and not any(
        lo <= extreme["local_hour"] < hi for lo, hi in (morning, afternoon)
    ):
        text += (
            f" The highest reading on these dates, {extreme['pm25']:.1f} µg/m³ at "
            f"{extreme['local_hour']:02d}:00 on {extreme['local_date']}, falls "
            "outside both class windows."
        )
        text += (
            f" Without {extreme['local_date']} the pooled mean at "
            f"{extreme['local_hour']:02d}:00 falls from "
            f"{extreme['mean_at_hour']:.2f} to {extreme['mean_at_hour_without']:.2f} "
            f"and the highest hour moves to {extreme['peak_hour_without']:02d}:00."
        )
        if extreme["local_date"].endswith("-07-04"):
            text += (
                " The date and hour fit Independence Day evening fireworks (not "
                "confirmed from a source), which would explain the late-evening "
                "rise in the summer line."
            )
    return [
        "## PM2.5 through the day",
        "",
        f"![Hour-of-day PM2.5 on the retained dates]({link('hourly_profile.png')})",
        "",
        text,
        "",
        f"[Hourly profile data]({link('hourly_profile.csv')}) · "
        f"[PDF]({link('hourly_profile.pdf')})",
        "",
    ]
