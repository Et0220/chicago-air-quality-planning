"""Publication artifacts for the frozen S17 comparison (no model fitting)."""

import os
import shlex

from analysis.calibration import DEFAULT_SNAPSHOT, ROOT, utc


def plots(result, output, policy):
    # Keep caches inside the writable project; use the noninteractive backend.
    os.environ.setdefault("MPLCONFIGDIR", str(ROOT / "tmp/matplotlib"))
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {"font.size": 10, "axes.spines.top": False, "axes.spines.right": False}
    )
    colors = {"raw": "#9c536b", "corrected": "#167b8c"}
    fig, axes = plt.subplots(1, 2, figsize=(12, 5), layout="constrained")
    for ax, stratum, label in zip(
        axes,
        ("primary", "exploratory"),
        (
            f"Primary: ≤{policy['primary_km']:g} km",
            f"Exploratory: >{policy['primary_km']:g}–{policy['exploratory_km']:g} km",
        ),
        strict=True,
    ):
        values = [
            r
            for r in result["reference_hours"]
            if r["split"] == "holdout" and r["stratum"] == stratum
        ]
        for key, title in (
            ("raw", "CF1 before correction"),
            ("corrected", "EPA corrected"),
        ):
            ax.scatter(
                [r["reference"] for r in values],
                [r[key] for r in values],
                s=26,
                alpha=0.55,
                color=colors[key],
                label=title,
                marker="o" if key == "raw" else "^",
            )
        extrema = [
            v for r in values for v in (r["raw"], r["corrected"], r["reference"])
        ]
        low, high = min([0, *extrema]), max([1, *extrema])
        pad = (high - low) * 0.05
        ax.plot(
            [low - pad, high + pad],
            [low - pad, high + pad],
            color="#727c83",
            linestyle="--",
            linewidth=1,
            label="1:1",
        )
        ax.set(
            xlim=(low - pad, high + pad),
            ylim=(low - pad, high + pad),
            xlabel="AirNow hourly PM2.5 (µg/m³)",
            ylabel="Mean of paired sensors (µg/m³)",
            title=f"{label}\n{len(values)} reference-hours",
        )
        ax.grid(alpha=0.15)
        ax.legend(loc="upper left", fontsize=8)
    fig.suptitle("Holdout agreement with nearby AirNow stations", fontsize=14)
    fig.savefig(output / "holdout_scatter.png", dpi=180)
    fig.savefig(
        output / "holdout_scatter.pdf",
        metadata={"CreationDate": None, "ModDate": None},
    )
    plt.close(fig)

    mapping = {m["sensor_id"]: m for m in result["matches"]}
    values = sorted(
        result["per_sensor"],
        key=lambda r: (
            r["stratum"] != "primary",
            mapping[r["sensor_id"]]["distance_km"] or 0,
        ),
    )
    fig, ax = plt.subplots(
        figsize=(12, max(5, len(values) * 0.36)), layout="constrained"
    )
    labels = []
    for y, row in enumerate(values):
        m = mapping[row["sensor_id"]]
        d = (
            f"{m['distance_km']:.2f} km"
            if m["distance_km"] is not None
            else "no location"
        )
        labels.append(f"{row['sensor_id']} · {m['site_name']} · {d} · n={row['n']}")
        if row["n"]:
            ax.plot(
                [row["raw_mae"], row["corrected_mae"]],
                [y, y],
                color="#bbc3c9",
                linewidth=2,
                zorder=1,
            )
            for key in ("raw", "corrected"):
                ax.scatter(
                    row[key + "_mae"],
                    y,
                    color=colors[key],
                    s=40,
                    marker="o" if key == "raw" else "^",
                    zorder=2,
                )
    for key, label in (
        ("raw", "CF1 before correction"),
        ("corrected", "EPA corrected"),
    ):
        ax.scatter(
            [], [], color=colors[key], label=label, marker="o" if key == "raw" else "^"
        )
    ax.set(
        yticks=range(len(values)),
        yticklabels=labels,
        xlabel="Holdout mean absolute error (µg/m³; lower is better)",
        title=f"Sensor-by-sensor results · >{policy['primary_km']:g} km "
        "pairs are exploratory",
    )
    ax.invert_yaxis()
    ax.grid(axis="x", alpha=0.2)
    ax.legend(loc="lower right")
    fig.savefig(output / "sensor_mae.png", dpi=180)
    fig.savefig(
        output / "sensor_mae.pdf", metadata={"CreationDate": None, "ModDate": None}
    )
    plt.close(fig)


def number(value, digits=3):
    return "—" if value is None else f"{value:.{digits}f}"


def write_report(bundle, summary, result, snapshot, output, report):
    p = bundle["policy"]
    report.parent.mkdir(parents=True, exist_ok=True)

    def link(path):
        return os.path.relpath(path, report.parent)

    reproduce = ".venv/bin/python -m analysis.calibration"
    if snapshot.resolve() != DEFAULT_SNAPSHOT:
        reproduce += " --snapshot " + shlex.quote(os.path.relpath(snapshot, ROOT))
        reproduce += " --report " + shlex.quote(os.path.relpath(report, ROOT))
    headline = next(
        m
        for m in result["metrics"]
        if m["split"] == "holdout"
        and m["stratum"] == "primary"
        and m["grain"] == "reference_hour"
    )
    first, last = (headline.get("first_hour"), headline.get("last_hour"))
    sensor_count = sum(m["match_status"] == "matched" for m in result["matches"])
    ref_count = len({m["site_id"] for m in result["matches"] if m["site_id"]})
    subset = [
        r
        for r in result["pairs"]
        if r["split"] == "holdout" and r["stratum"] == "primary"
    ]
    baseline_times = [t for r in bundle["references"] for t in r["hours"]]
    train_hours = (
        utc(p["holdout_start_utc"]) - utc(p["start_utc"])
    ).total_seconds() / 3600
    lines = [
        "# S17 — PurpleAir–AirNow matching and correction evaluation",
        "",
        f"Frozen Silver statement: **{bundle['statement_at_utc']} UTC**. "
        "This is an interim nearby-station agreement check during the active campaign.",
        "",
        f"Primary holdout MAE: **{number(headline['raw_mae'])} → "
        f"{number(headline['corrected_mae'])} µg/m³**; signed bias: "
        f"**{number(headline['raw_bias'])} → "
        f"{number(headline['corrected_bias'])} µg/m³**. "
        f"The denominator is {headline['n']} reference-hours at {headline['sites']} "
        f"stations, covering {headline['hours']} distinct UTC hours over "
        f"{headline['days']} UTC dates ({first} through {last}). "
        f"There are {len(subset)} underlying sensor-hour pairs. "
        "A lower pooled error does not establish improvement at every sensor.",
        "",
        "## Reproduce and update",
        "",
        "Install the project analysis extra with Python 3.15 if needed: "
        "`.venv/bin/python -m pip install -e '.[analysis,warehouse,dev]'`.",
        "",
        "Reproduce this frozen result without Snowflake or an API call:",
        "",
        "```sh",
        reproduce,
        "```",
        "",
        "For a later snapshot, use a new directory "
        "(existing snapshots cannot be replaced):",
        "",
        "```sh",
        ".venv/bin/python -m analysis.calibration --extract \\",
        "  --snapshot output/calibration/next_review/snapshot.json.gz \\",
        "  --report output/calibration/next_review/report.md",
        "```",
        "",
        "Keep the same frozen cohort, baseline and split to compare snapshots. "
        "AirNow revisions and later Silver loads can change old hours; never splice "
        "different snapshot results together or tune the EPA formula "
        "using this holdout.",
        "",
        "## Spatial assignment",
        "",
        f"{sensor_count}/{len(result['matches'])} sensors are spatially matched to "
        f"{ref_count} reference stations. Eligibility is fixed using the pre-campaign "
        f"review ({min(baseline_times)} through {max(baseline_times)}): at least "
        f"{p['reference_minimum_baseline_hours']}/72 valid PM2.5 hours and membership "
        "in the study counties. Every sensor selects the nearest eligible station "
        "by Haversine distance (Earth radius 6371.0088 km); "
        "exact ties use source site ID. "
        "Nine- and twelve-digit AirNow IDs remain unchanged. No AQS monitor-method "
        "crosswalk or FRM/FEM qualification is inferred from a station ID.",
        "",
        f"Primary: ≤{p['primary_km']} km. Exploratory: >{p['primary_km']}–"
        f"{p['exploratory_km']} km, reported separately. More distant sensors remain "
        "unmatched. Assignments use the reviewed pre-campaign sensor coordinates, "
        "never holdout concentrations or the number of available holdout hours. "
        f"Every contributing PA report and the same-hour AirNow metadata must be "
        f"within {p['maximum_coordinate_drift_km']} km of their baseline locations; "
        "all same-hour distances must also stay inside their fixed distance stratum. "
        "Moved/missing coordinates are excluded for review, not silently remapped.",
        "",
        "Nearest-site matching naturally favors spatial proximity, but **no physical "
        "collocations have been verified**. Public coordinates do not establish inlet "
        "height, airflow or site conditions. EPA's testing guidance describes much "
        "closer placement (within 20 m horizontally), and at least 30 consecutive "
        "days of base field testing. This short, kilometer-separated campaign does "
        "not meet that design. "
        "[EPA sensor testing FAQ](https://www.epa.gov/air-sensor-toolbox/"
        "frequently-asked-questions-reports-air-sensor-performance-testing-protocols).",
        "",
        "## Temporal pairing, quality and split",
        "",
        "AirNow HourlyAQObs timestamps denote the beginning of the UTC measurement "
        "hour. Join exactly to the PA report-time hour [h,h+1); no time-zone offset, "
        "lag search, interpolation or nearest-hour substitution is used. The "
        "reference is the raw hourly PM25 concentration, **not the NowCast AQI**. "
        "AirNow values are preliminary and revisionable. "
        "[Official file specification](https://docs.airnowapi.org/docs/HourlyAQObsFactSheet.pdf).",
        "",
        "Use closed, eligible campaign PA_HOURLY rows: ≥17 unique valid reports, "
        "≥17 distinct 3-minute response bins, ≥35 minutes span, both CF1 channels "
        "and humidity, outdoor/fresh observations and the existing A/B screens. "
        "These are sampled hourly estimates, not continuous hourly means. "
        "Compare `pm25_cf1_mean` to `pm25_corrected` on exactly the same hours and "
        "accepted reports; `raw_mean_all_reports` would confound filtering with "
        "correction. Negative corrected results are retained, not clipped. "
        f"[Silver QC and fixed EPA correction]"
        f"({link(ROOT / 'docs/purpleair_methods.md')}).",
        "",
        "Only present, concentration-usable AirNow PM25 observations in µg/m³ "
        "are accepted. Blank, AQI-only, withdrawn, negative/unusable concentrations "
        "or missing hours are excluded with explicit reasons. Keep the assigned "
        "reference when it has no observation; do not use an older revision or "
        "a farther station as a substitute.",
        "",
        f"Train: [{p['start_utc']}, {p['holdout_start_utc']}); holdout: "
        f"[{p['holdout_start_utc']}, {p['end_utc']}). The split is fixed at UTC "
        "midnight and applied identically to every sensor and reference. The train "
        f"window contains {train_hours:g} "
        "scheduled hours; **no local adjustment is fitted**. "
        "The published EPA formula was fixed in S16. This split supports a "
        "descriptive holdout evaluation of that formula, not evidence for a locally "
        "trained model. No random row split, hyperparameter search or holdout-driven "
        "sensor/threshold selection is performed.",
        "",
        "## Paired error metrics",
        "",
        "Bias = mean(sensor − reference); positive values indicate over-reading. "
        "MAE = mean(|sensor − reference|); RMSE = sqrt(mean((sensor − reference)²)). "
        "All values below are µg/m³. Positive MAE reduction means improvement.",
        "",
        "The primary regional summary averages accepted co-paired sensors within "
        "each reference × UTC hour × distance stratum **before** calculating errors. "
        "Each reference-hour then has equal weight. Sensor-hours are also shown "
        "as diagnostics; sensors sharing a station/hour are not independent "
        "reference-site replicates. Reference-hours remain serially correlated, "
        "and station availability can vary. No confidence interval or significance "
        "claim is made from this short record.",
        "",
        "| Split | Distance | Grain | N | Sites | Hours | Raw bias | EPA bias | "
        "Raw MAE | EPA MAE | MAE reduction | Raw RMSE | EPA RMSE |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | "
        "---: | ---: | ---: |",
    ]
    for m in result["metrics"]:
        lines.append(
            f"| {m['split']} | {m['stratum']} | {m['grain']} | {m['n']} | "
            f"{m['sites']} | {m['hours']} | "
            + " | ".join(
                number(m[k])
                for k in (
                    "raw_bias",
                    "corrected_bias",
                    "raw_mae",
                    "corrected_mae",
                    "mae_reduction",
                    "raw_rmse",
                    "corrected_rmse",
                )
            )
            + " |"
        )
    lines += [
        "",
        f"![Holdout paired concentrations]({link(output / 'holdout_scatter.png')})",
        "",
        "## Sensor-level holdout and matching distances",
        "",
        "| Sensor | Reference | Distance km | Stratum | Paired hours | "
        "Raw bias | EPA bias | Raw MAE | EPA MAE |",
        "| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    per_sensor = {r["sensor_id"]: r for r in result["per_sensor"]}
    for m in result["matches"]:
        r = per_sensor[m["sensor_id"]]
        lines.append(
            f"| {m['sensor_id']} | {m['site_id'] or 'unmatched'} "
            f"{m['site_name'] or ''} | {number(m['distance_km'])} | "
            f"{m['stratum']} | {r['n']} | "
            + " | ".join(
                number(r[k])
                for k in ("raw_bias", "corrected_bias", "raw_mae", "corrected_mae")
            )
            + " |"
        )
    improved = sum(r["n"] > 0 and r["mae_reduction"] > 0 for r in result["per_sensor"])
    measured = sum(r["n"] > 0 for r in result["per_sensor"])
    lines += [
        "",
        f"MAE decreased for {improved}/{measured} sensors with holdout pairs. "
        "This count includes the separately labeled exploratory sensors.",
        "",
        f"![Sensor-level MAE]({link(output / 'sensor_mae.png')})",
        "",
        "## Exclusions and coverage",
        "",
        "Mutually exclusive first-failure reasons across the frozen PA campaign "
        "hour grid (including its current open hour):",
        "",
        "| Outcome | Sensor-hours |",
        "| --- | ---: |",
    ]
    lines.extend(f"| {k} | {v} |" for k, v in result["funnel"].items())
    for split in ("train", "holdout"):
        hours = {r["hour_utc"] for r in result["audit"] if r["split"] == split}
        paired = {r["hour_utc"] for r in result["pairs"] if r["split"] == split}
        lines += [
            "",
            f"{split}: {len(paired)}/{len(hours)} distinct loaded grid hours "
            "have at least one pair. These are observed snapshot counts, not "
            "a completeness claim for the planned end of the campaign.",
        ]
    check_path = output / "warehouse_check.json"
    if check_path.exists():
        import json

        check = json.loads(check_path.read_text())
        if (
            check.get("status") == "verified"
            and check.get("source_query_id") == bundle["snowflake_query_id"]
        ):
            lines += [
                "",
                "## Verification",
                "",
                "Unit tests cover date isolation and holdout-value perturbations, "
                "spatial thresholds, missing/withdrawn references, coordinate drift, "
                "lineage integrity and known error calculations. Run "
                "`.venv/bin/python -m pytest tests/test_calibration.py -q`.",
                "",
                f"An independent Snowflake SQL calculation reproduced all "
                f"{check['groups_verified']} split × distance × aggregation groups "
                "within 1e-9 for counts, bias, MAE and RMSE using the same frozen "
                "query result and mapping. "
                f"[SQL]({link(output / 'validation.sql')}); "
                f"[captured verification]({link(check_path)}). "
                "[RESULT_SCAN](https://docs.snowflake.com/en/sql-reference/functions/"
                "result_scan) expires after 24 hours; the offline snapshot remains "
                "available for permanent reproduction.",
            ]
    lines += [
        "",
        "## Evidence and limitations",
        "",
        f"- Frozen input: [snapshot]({link(snapshot)}), SHA-256 "
        f"`{summary['snapshot_sha256']}`.",
        f"- Snowflake SELECT query: `{bundle['snowflake_query_id']}`. All "
        "source tables and the processed-batch ledger are exported by one "
        "UNION ALL statement, so a concurrent atomic Silver refresh cannot "
        "mix versions across separate extraction queries. "
        "[Snowflake statement isolation](https://docs.snowflake.com/en/"
        "sql-reference/transactions#read-committed-isolation-level).",
        f"- [Metrics and provenance]({link(output / 'metrics.json')}), "
        f"[paired observations]({link(output / 'pairs.csv')}), "
        f"[reference-hour aggregates]({link(output / 'reference_hours.csv')}), "
        f"[every grid hour and exclusion]({link(output / 'audit.csv')}), "
        f"[spatial assignments]({link(output / 'matches.csv')}).",
        "- Each pair retains PA/AirNow row hashes, Silver method versions and "
        "AirNow source record/snapshot identities. PA contributor IDs, "
        "coordinates, source SQL and immutable Bronze commit identities are "
        "retained in the compressed snapshot. Baseline file hashes freeze "
        "the pre-campaign selection evidence.",
        "- EPA history currently ends before this December campaign and "
        "provides no simultaneous AQS comparator. AirNow is a nearby "
        "preliminary reference, not independent certified ground truth.",
        "- Spatial gradients, unverified siting, winter-only short coverage "
        "and the sampled PA hourly mean can contribute to differences. "
        "These metrics describe this frozen cohort and period, not all of "
        "Chicago or performance across seasons and high-pollution events.",
        "- S17 implementation and reproducibility are complete; empirical "
        "validation remains provisional until a longer campaign record is "
        "available. Re-run on later data with the same choices; retain "
        "both improving and worsening sensor results.",
        "",
    ]
    report.write_text("\n".join(lines))
