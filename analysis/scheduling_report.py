"""Generate S19 findings and the figure of seasonal distributions."""

import json
import os
import shlex
from math import ceil

from analysis.scheduling import PRIMARY_REPORT, PRIMARY_SNAPSHOT, ROOT, SEASONS, WINDOWS


def select(rows, season="All", day_type="All"):
    return [r for r in rows if r["season"] == season and r["day_type"] == day_type]


def plot(summary, output):
    os.environ.setdefault("MPLCONFIGDIR", str(ROOT / "tmp/matplotlib"))
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    groups = summary["monitor_groups"]
    cols = min(2, len(groups))
    rows = ceil(len(groups) / cols)
    fig, axes = plt.subplots(
        rows,
        cols,
        figsize=(5.6 * cols, 4.1 * rows + 0.6),
        sharey=True,
        layout="constrained",
        squeeze=False,
    )
    panels = list(axes.flat)
    venues = {v["venue_key"]: v for v in summary["venues"]}
    colors = ("#136f86", "#992d58")
    for ax, group in zip(panels, groups, strict=False):
        key = group["representative"]
        series = {
            (r["season"], r["window"]): r
            for r in summary["distributions"]
            if r["venue_key"] == key and r["day_type"] == "All"
        }
        labels = []
        for i, season in enumerate(SEASONS):
            first = series.get((season, "morning"))
            labels.append(f"{season}\nn={first['days']}" if first else season)
            for j, window in enumerate(WINDOWS):
                row = series.get((season, window))
                if not row:
                    continue
                x = i + (j - 0.5) * 0.33
                ax.vlines(x, row["p10"], row["p90"], color=colors[j], linewidth=1.4)
                ax.vlines(x, row["p25"], row["p75"], color=colors[j], linewidth=6)
                ax.scatter(
                    x,
                    row["median"],
                    marker="o",
                    color="white",
                    edgecolor=colors[j],
                    s=33,
                    zorder=3,
                )
        ax.set_xticks(range(len(SEASONS)), labels)
        names = " / ".join(venues[k]["venue_name"] for k in group["venue_keys"])
        detail = (
            f"{venues[key]['distance_km']:.2f} km"
            if len(group["venue_keys"]) == 1
            else f"Shared monitor {group['monitor_key']}"
        )
        ax.set_title(f"{names}\n{detail}", fontsize=11)
        ax.grid(axis="y", alpha=0.18)
        ax.spines[["top", "right"]].set_visible(False)
    for ax in panels[len(groups) :]:
        ax.set_visible(False)
    for ax in axes[:, 0]:
        ax.set_ylabel("Daily window mean PM2.5 (µg/m³)")
    for color, label in zip(colors, ("Morning", "Afternoon"), strict=True):
        panels[min(1, len(groups) - 1)].plot(
            [], [], color=color, linewidth=3, label=label
        )
    panels[min(1, len(groups) - 1)].legend(loc="upper right", frameon=False)
    fig.suptitle("Historical PM2.5 by session and season on shared dates", fontsize=15)
    fig.supxlabel("Dot = median   Thick bar = 25th–75th   Thin bar = 10th–90th")
    fig.savefig(output / "seasonal_pm25.png", dpi=180)
    fig.savefig(
        output / "seasonal_pm25.pdf", metadata={"CreationDate": None, "ModDate": None}
    )
    plt.close(fig)


def window_rows(summary, season="All", day_type="All"):
    return {
        (r["venue_key"], r["window"]): r
        for r in select(summary["distributions"], season, day_type)
    }


def time_shifts(summary, season="All", day_type="All"):
    return {
        r["venue_key"]: r
        for r in select(summary["contrasts"], season, day_type)
        if r["comparison"] == "afternoon_minus_morning"
    }


def write_report(summary, snapshot, output, report):
    report.parent.mkdir(parents=True, exist_ok=True)

    def link(path):
        return os.path.relpath(path, report.parent)

    coverage, policy = summary["coverage"], summary["policy"]
    n = coverage["shared_days"]
    venues = summary["venues"]
    names = {v["venue_key"]: v["venue_name"] for v in venues}
    groups = summary["monitor_groups"]
    group_names = {
        g["representative"]: " / ".join(names[key] for key in g["venue_keys"])
        for g in groups
    }
    overall = window_rows(summary)
    shifts = time_shifts(summary)
    lowest = min(overall.values(), key=lambda r: r["mean"])
    lowest_name = names[lowest["venue_key"]]
    threshold = policy["elevated_pm25_ug_m3"]
    command = ".venv/bin/python -m analysis.scheduling"
    default = snapshot.resolve() == PRIMARY_SNAPSHOT
    if not default:
        command += " --snapshot " + shlex.quote(os.path.relpath(snapshot, ROOT))
    if report.resolve() != PRIMARY_REPORT:
        command += " --report " + shlex.quote(os.path.relpath(report, ROOT))
    lines = [
        "# S19 — Historical PM2.5 comparison on shared dates",
        "",
        f"The {len(venues)} selected parks had **{n} shared Chicago dates** between "
        f"**{coverage['first_date']} and {coverage['last_date']}**. Each date has "
        f"at least two matched hourly readings per session at all "
        f"{len(groups)} monitor series.",
        "",
        f"The lowest pooled mean was **{lowest['mean']:.2f} µg/m³** "
        f"for {lowest_name} in the {lowest['window']}.",
        "",
        "| Venue | EPA monitor | Distance | Morning mean | Afternoon mean | "
        "Afternoon − morning | Afternoon lower |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for v in venues:
        key, name = v["venue_key"], v["venue_name"]
        shift = shifts[key]
        lines.append(
            f"| {name} | {v['assigned_id']} | {v['distance_km']:.2f} km | "
            f"{overall[key, 'morning']['mean']:.2f} | "
            f"{overall[key, 'afternoon']['mean']:.2f} | {shift['mean']:+.2f} | "
            f"{shift['days_lower']}/{n} ({shift['days_lower'] / n:.1%}) |"
        )
    for g in groups:
        if len(g["venue_keys"]) > 1:
            lines += [
                "",
                f"**{group_names[g['representative']]} share EPA monitor "
                f"`{g['monitor_key']}`.** Their input hourly values and source "
                "row hashes reconcile exactly. Each park retains its own distance. "
                "The seasonal figure, location contrasts, and episode totals use "
                "the shared series once.",
            ]
    lines += [
        "",
        "Concentrations and differences are in µg/m³. Each session mean gives "
        "equal weight to each shared local date. Positive afternoon-minus-morning "
        "values indicate higher concentrations in the afternoon. Differences use "
        "unrounded daily means.",
        "",
        "## Comparing locations on the same dates",
        "",
        "Location differences compare the same session on each shared date. "
        "Each pair of monitor series appears once.",
        "",
        "| Location A | Location B | Window | Days | Mean A − B | Median A − B | "
        "Days A lower | Tied |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in select(summary["contrasts"]):
        if r["comparison"] in WINDOWS:
            left, right = (
                group_names[r[key]] for key in ("venue_key", "comparison_venue")
            )
            lines.append(
                f"| {left} | {right} "
                f"| {r['comparison'].title()} | {r['days']} | {r['mean']:+.2f} | "
                f"{r['median']:+.2f} | {r['days_lower']} | {r['days_tied']} |"
            )
    lines += [
        "",
        "## Seasonal and day-type differences",
        "",
        f"![Seasonal PM2.5 distributions]({link(output / 'seasonal_pm25.png')})",
        "",
        "| Group | Venue | Days | Morning mean | Afternoon mean | Paired difference |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for season, day_type in [
        *((s, "All") for s in SEASONS),
        ("All", "Weekday"),
        ("All", "Weekend"),
    ]:
        by_window = window_rows(summary, season, day_type)
        for key in group_names:
            r = time_shifts(summary, season, day_type).get(key)
            if not r:
                continue
            label = day_type if season == "All" else season
            m, a = (by_window[key, w]["mean"] for w in WINDOWS)
            lines.append(
                f"| {label} | {group_names[key]} | {r['days']} | {m:.2f} | "
                f"{a:.2f} | {r['mean']:+.2f} |"
            )
    lines += [
        "",
        "Meteorological seasons pool calendar dates by month. Weekdays are "
        "Monday through Friday, and weekends are Saturday and Sunday. The figure "
        "uses distributions of daily session means. The CSV contains quantiles "
        "and counts for each venue, season, day type and window.",
        "",
        "## Coverage and sensitivity",
        "",
        f"Independent early/late window coverage supports "
        f"{coverage['independent_overlap_days']} common-date candidates. "
        f"Exact hourly overlap excludes {coverage['common_hour_exclusions']} of "
        f"those dates. Both windows have all three common hours on "
        f"{coverage['complete_window_days']} dates.",
        "",
        "| Venue | Independently eligible dates | Morning matched hours | "
        "Afternoon matched hours | Complete-window PM − AM |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    complete = {
        r["venue_key"]: r["mean"]
        for r in select(summary["complete_contrasts"])
        if r["comparison"] == "afternoon_minus_morning"
    }
    for key, name in names.items():
        m, a = (overall[key, w]["observation_hours"] for w in WINDOWS)
        sensitivity = f"{complete[key]:+.2f}" if key in complete else "—"
        lines.append(
            f"| {name} | {coverage['independently_eligible_days'][key]} | "
            f"{m} | {a} | {sensitivity} |"
        )
    lines += [
        "",
        "The table reports the S18 assignment distance for each venue. The historical "
        "facts come from the same EPA 88101 monitor keys and rounded coordinates "
        "selected in S18. The distances describe proximity to each park point. "
        "The observations describe conditions at the monitors during this "
        "coverage period. Hourly readings from nearby days can be correlated.",
        "",
        f"## Consecutive hours above {threshold:g} µg/m³",
        "",
        "Episodes use all available UTC hours on the same retained local dates, "
        "including hours outside the two sessions. A missing, excluded or "
        "non-elevated hour breaks a run. An episode touching missing data has "
        "a reported duration limited to the observed part.",
        "",
        "| Venue | Observed / possible hours | Episodes | Elevated hours | "
        "Longest episode (hours) | Episodes next to missing data |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in summary["episode_summary"]:
        lines.append(
            f"| {group_names[r['venue_key']]} | {r['observed_hours']:,} / "
            f"{r['expected_hours']:,} | {r['episodes']} | {r['elevated_hours']} | "
            f"{r['longest_observed_hours']} | {r['episodes_adjacent_to_missing']} |"
        )
    evidence_path = output / "episode_verification.json"
    if evidence_path.exists():
        check = json.loads(evidence_path.read_text())
        if check["snapshot_sha256"] == summary["snapshot_sha256"]:
            lines += [
                "",
                "Independent Snowflake SQL reproduced starts, ends, durations "
                f"and peaks for all {check['episodes_verified']} episodes. "
                f"[Episode verification]({link(evidence_path)}).",
            ]
    profile_path = output / "hourly_profile.csv"
    if profile_path.exists():
        import csv

        from analysis import hourly_profile

        with profile_path.open(newline="") as handle:
            hourly_rows = [
                {
                    **r,
                    "local_hour": int(r["local_hour"]),
                    "mean": float(r["mean"]),
                    "median": float(r["median"]),
                }
                for r in csv.DictReader(handle)
            ]
        windows = {k: tuple(v) for k, v in policy["windows"].items()}
        lines += [""] + hourly_profile.section_lines(
            hourly_rows,
            windows,
            lambda name: link(output / name),
            summary.get("hourly_extreme"),
        )
    uncertainty_path = output / "uncertainty.csv"
    if uncertainty_path.exists():
        import csv

        from analysis.uncertainty import section_lines

        with uncertainty_path.open(newline="") as handle:
            rows = [
                {
                    **r,
                    **{
                        k: float(r[k])
                        for k in (
                            "mean_diff",
                            "ci95_low",
                            "ci95_high",
                            "median_diff",
                            "sign_test_p",
                            "wilcoxon_p",
                        )
                    },
                    **{
                        k: int(r[k])
                        for k in (
                            "days",
                            "days_lower",
                            "days_higher",
                            "days_tied",
                            "block_days",
                            "resamples",
                        )
                    },
                }
                for r in csv.DictReader(handle)
            ]
        lines += [""] + section_lines(rows, group_names)
    lines += [
        "",
        "## Reproduction",
        "",
        f"The frozen Snowflake query `{summary['source_query_id']}` returned "
        "the hourly facts, the SQL matched windows, and the archive commit ledger "
        f"at {summary['snapshot_utc']} UTC. Python independently verified "
        f"all {coverage['sql_windows_verified']:,} venue/date/window counts and "
        "means against those SQL results. The snapshot retains both the S18 "
        "mapping hash and the warehouse commit identities.",
        "",
        "Use Python 3.15 with the project analysis extra to replay the snapshot "
        "offline.",
        "",
        "```sh",
        command,
        "```",
        "",
        f"[Source snapshot]({link(snapshot)}) · "
        f"[Monitor membership]({link(output / 'monitor_membership.csv')}) · "
        f"[Daily window pairs]({link(output / 'daily.csv')}) · "
        f"[Distributions]({link(output / 'distributions.csv')}) · "
        f"[Paired differences]({link(output / 'contrasts.csv')}) · "
        f"[Complete-window results]({link(output / 'complete_contrasts.csv')}) · "
        f"[Episodes]({link(output / 'episodes.csv')}) · "
        f"[Uncertainty]({link(output / 'uncertainty.csv')}) · "
        f"[Notebook]({link(ROOT / 'analysis/scheduling.ipynb')}).",
        "",
    ]
    report.write_text("\n".join(lines))
