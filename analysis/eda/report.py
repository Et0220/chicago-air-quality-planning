"""Publish tables and figures from the read-only S25 snapshot."""

# Report templates retain complete Markdown links and table cells.
# ruff: noqa: E501

import os
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

from analysis.calibration import ROOT, csv_write, utc
from analysis.eda.plots import parameter_label, plot_all
from analysis.eda.study import airnow_counts


def number(value, digits=0):
    return "—" if value is None else f"{value:,.{digits}f}"


def percent(part, total):
    return f"{100 * (part or 0) / total:.1f}%" if total else "—"


def local(value):
    return (
        utc(value)
        .astimezone(ZoneInfo("America/Chicago"))
        .strftime("%b %d, %Y %H:%M %Z")
    )


def table(headers, data):
    return "\n".join(
        "| " + " | ".join(map(str, row)) + " |"
        for row in (headers, ["---"] * len(headers), *data)
    )


def link(target, report):
    return Path(os.path.relpath(target, report.parent)).as_posix()


def archive_section(bundle, output, report):
    overall = [r for r in bundle["epa"] if r["archive_year"] is None]
    staged_bytes = sum(int(r["input_bytes"] or 0) for r in bundle["scale"])
    loaded = bundle["historical"]["loaded_rows"]
    return f"""## EPA AirData archive

The nationwide hourly archive has **{
        loaded:,} records** across 1990–2026. The staged CSV inputs total **{
        staged_bytes
        / 1e9:,.1f} GB**. Counts reconcile to the frozen load by archive year and EPA parameter. The published 2026 catalog covers part of the year.

![National archive volume and per-pollutant concentration histograms]({
        link(output / "epa_archive.png", report)
    })

Statistics use the standardized unit for each pollutant. Histogram bins partition all nonmissing records, including zeros and negative readings. Percentiles are approximate. A qualifier or high tail identifies rows to inspect. Regulatory exceedances require pollutant-specific averaging and methods.

{
        table(
            [
                "Parameter",
                "Unit",
                "Rows",
                "Sites",
                "Monitor series",
                "Missing",
                "Negative",
                "Qualified",
                "P05",
                "Median",
                "P95",
                "P99",
                "Range",
            ],
            [
                [
                    f"{parameter_label(r['parameter_code'])} ({r['parameter_code']})",
                    r["unit"] or "Unknown",
                    number(r["row_count"]),
                    number(r["sites"]),
                    number(r["monitors"]),
                    number(r["missing"] or 0),
                    number(r["negative"] or 0),
                    number(r["qualified"] or 0),
                    number(r["p05"], 3),
                    number(r["p50"], 3),
                    number(r["p95"], 3),
                    number(r["p99"], 3),
                    f"{number(r['minimum'], 3)} to {number(r['maximum'], 3)}",
                ]
                for r in overall
            ],
        )
    }

**Reading the Missing column.** It counts null concentrations and is 0 for every pollutant because EPA does not publish a row for an hour that was not measured: a missing observation is a missing row, not an empty cell. Real gaps are therefore measured in the Chicago coverage section below as *Unobserved hours in spans*.

**Extreme values.** The maxima (for example CO 65,900 ppb, PM10 61,498 µg/m³) and the negative minima (down to −1,647.7 µg/m³ for PM2.5 non-FRM/FEM) are kept and flagged, not deleted. We did not trace individual records to a cause; a high tail or a qualifier only marks rows worth inspecting. The Chicago scheduling study reads only PM2.5 (88101) at four monitor series on its retained dates. The highest hourly reading there falls at 22:00 local, outside both class windows ([hour-of-day profile](analysis_findings.md#pm25-through-the-day)), and the episode and window statistics use the same data, so the national extremes above do not enter them.

[Annual counts, units, percentile estimates and flag counts]({
        link(output / "epa_profile.csv", report)
    })
"""


def chicago_section(bundle, output, report):
    groups = defaultdict(list)
    for row in bundle["chicago"]:
        if row["season"] is None:
            groups[row["parameter_code"]].append(row)
    coverage = []
    for code, rows in sorted(groups.items()):
        eligible = [r for r in rows if r["eligible_hours"]]
        years = [r["local_year"] for r in eligible]
        coverage.append(
            [
                f"{parameter_label(code)} ({code})",
                f"{min(years)}–{max(years)}",
                len({r["monitor_key"] for r in eligible}),
                number(sum(r["eligible_hours"] for r in eligible)),
                number(sum(r["unobserved_hours_in_span"] or 0 for r in rows)),
            ]
        )
    return f"""## Chicago-area PM2.5 coverage

Chicago-area records use the project study boundary. Coverage is grouped by Chicago calendar year and EPA monitor key. A gap is an unobserved aligned UTC hour between that series' first and last aligned sample in the year. Sampling schedules, start and end dates, and missing records all affect the gap measure. Eligible concentrations are hour-aligned, nonnegative, in µg/m³ and outside the superseded-method category.

{table(["Parameter", "Years with eligible hours", "Eligible monitor series", "Eligible monitor-hours", "Unobserved hours in spans"], coverage)}

![Eligible Chicago monitor series and within-span coverage by year]({link(output / "chicago_coverage.png", report)})

The five-park scheduling result uses the stricter S19 common-date filter. It has 411 dates across four distinct monitor series. Garfield and Douglass share Liberty School. [Scheduling comparison]({link(ROOT / "docs/analysis_findings.md", report)})

[Monitor-year and seasonal detail]({link(output / "chicago_monitor_coverage.csv", report)})
"""


def live_section(bundle, output, report):
    data = bundle["live"]
    accepted = sum(r["is_eligible"] for r in data["pa_hours"])
    pa_table = table(
        [
            "Cohort",
            "Reporting sensors",
            "Usable sensors",
            "Distinct reports",
            "Usable",
            "Replayed deliveries",
            "Missing RH",
            "Missing channel",
            "Age >180 s",
            "Median interval (s)",
            "P95 age (s)",
            "P95 A/B gap",
            "RH P05–P95 (%)",
        ],
        [
            [
                r["cohort"],
                r["reporting_sensors"],
                r["usable_sensors"],
                number(r["reports"]),
                percent(r["usable_reports"], r["reports"]),
                number(r["duplicate_deliveries"]),
                number(r["missing_humidity"] or 0),
                number(r["missing_channels"] or 0),
                number(r["late_over_180_seconds"] or 0),
                number(r["interval_p50_seconds"], 1),
                number(r["report_age_p95_seconds"], 1),
                number(r["ab_gap_p95"], 2),
                f"{number(r['humidity_p05'], 1)}–{number(r['humidity_p95'], 1)}",
            ]
            for r in data["pa_profile"]
        ],
    )
    air_table = table(
        [
            "Pollutant",
            "Station-hours",
            "Usable concentration",
            "Blank",
            "AQI only",
            "Withdrawn",
            "Negative raw",
            "Changed / repeated",
        ],
        [
            [
                pollutant,
                number(r["station_hours"]),
                percent(r["usable_concentration"], r["station_hours"]),
                number(r["blank"]),
                number(r["aqi_only"]),
                number(r["withdrawn"]),
                number(r["negative_raw"]),
                f"{number(r['changed_station_hours'])} / {number(r['repeated_station_hours'])}",
            ]
            for pollutant, r in airnow_counts(data["air_profile"]).items()
        ],
    )
    air_distribution = table(
        ["Pollutant", "Unit", "P05", "Median", "P95"],
        [
            [
                r["pollutant"],
                r["unit"],
                *(number(r[k], 2) for k in ("p05", "p50", "p95")),
            ]
            for r in sorted(data["air_profile"], key=lambda row: row["pollutant"])
            if r["usable_concentration"]
        ],
    )
    start = local(bundle["campaign"]["start_utc"])
    stop = local(bundle["campaign"]["stop_utc"])
    return f"""## PurpleAir and AirNow

The Silver profile uses committed records observed before the stated cutoff. This is the loaded scope. GCS may hold additional retrievals awaiting publication. The configured PurpleAir campaign runs from {start} to {stop} on a three-minute request schedule. Native report intervals are measured between distinct device timestamps. Age is the device timestamp-to-response delay.

### PurpleAir

{pa_table}

The campaign has **{accepted:,} QC-passing sensor-hours** out of {len(data["pa_hours"]):,} closed sensor-hour slots in Silver. A/B gaps use raw CF1 channel concentrations in µg/m³. Row-level flag counts can overlap.

[QC reason counts]({link(output / "purpleair_flags.csv", report)}) · [Closed sensor-hour detail]({link(output / "purpleair_hours.csv", report)})

### AirNow

{air_table}

The latest complete retrieval defines each station-hour slot. Changed on repeat is the number of station-hour keys with different observed payloads divided by the count seen in multiple snapshots in the Silver history. Preliminary AQI remains a separate measure.

Concentration percentile estimates use usable measurements in each unit.

{air_distribution}

![PurpleAir hourly sensor coverage and AirNow availability]({link(output / "live_quality.png", report)})

[Campaign PM2.5 coverage by AirNow station]({link(output / "airnow_pm25_stations.csv", report)}) · [AirNow profile by pollutant and unit]({link(output / "airnow_profile.csv", report)})
"""


def validation_section(bundle, output, report):
    calibr = bundle["calibration"]
    folder = (ROOT / bundle["calibration_path"]).parent
    metrics = [
        r
        for r in calibr["metrics"]
        if r["grain"] == "reference_hour" and r["split"] == "holdout"
    ]
    evidence = table(
        [
            "Distance stratum",
            "Reference-hours",
            "Stations",
            "Raw MAE",
            "Corrected MAE",
            "Raw signed bias",
            "Corrected signed bias",
        ],
        [
            [
                r["stratum"],
                r["n"],
                r["sites"],
                number(r["raw_mae"], 2),
                number(r["corrected_mae"], 2),
                number(r["raw_bias"], 2),
                number(r["corrected_bias"], 2),
            ]
            for r in metrics
        ],
    )
    return f"""## Cross-source coverage and validation

![Frozen S18 park-to-monitor assignments]({link(output / "venue_assignments.png", report)})

The closest assigned observations represent nearby monitoring points. Multiple park assignments can share one monitor. The mapping file retains assignment distances and gaps. [Venue mapping methods]({link(ROOT / "docs/venue_mapping.md", report)})

The approved EPA CF1 correction was checked on paired UTC hours against nearby AirNow PM2.5. Each reference station-hour gets equal weight after averaging its paired sensors. The primary and exploratory distance strata remain separate. This validation snapshot was read at **{local(calibr["statement_at_utc"])}**. It is a nearby-site comparison with preliminary AirNow values. EPA AirData's latest archive period precedes the live campaign.

All errors below are in µg/m³.

{evidence}

![Raw versus corrected PurpleAir compared with nearby AirNow in the holdout]({link(folder / "holdout_scatter.png", report)})

[Validation metrics]({link(ROOT / bundle["calibration_path"], report)}) · [Calibration methods and humidity-stratified errors]({link(folder / "report.md" if (folder / "report.md").exists() else ROOT / "docs/calibration_report.md", report)})
"""


def decisions(bundle):
    profiles = {r["cohort"]: r for r in bundle["live"]["pa_profile"]}
    campaign = profiles["campaign_3min"]
    trial = profiles.get("prior_trial")
    interval = number(campaign["interval_p50_seconds"], 1)
    if trial:
        cohort_reason = (
            f"The median distinct device interval was {interval} seconds in the campaign "
            f"and {number(trial['interval_p50_seconds'], 1)} seconds in the trial."
        )
    else:
        cohort_reason = f"The median distinct device interval was {interval} seconds in the campaign."
    return f"""## Findings that changed the design

1. **National archive depth and local PM2.5 support differ.** The volume chart covers 37 archive years, while the Chicago PM2.5 monitor chart starts later and varies by method. We use a fixed Chicago venue cohort with overlapping hours for scheduling decisions.
2. **Polling cadence and device report cadence differ.** {cohort_reason} We retain separate cohorts, deduplicate by device timestamp, and require distinct responses with sufficient hourly coverage.
3. **AirNow station-hour slots can be blank, AQI-only or revised.** We keep explicit status fields and use the latest complete snapshot so an earlier concentration cannot silently fill a withdrawal.
4. **Some parks share a monitor and coverage varies by distance.** We show assignments and gaps alongside comparisons, combine shared monitor series for episode counts, and report nearby primary and exploratory validation separately.
"""


def publish(bundle, snapshot, output, report):
    output.mkdir(parents=True, exist_ok=True)
    report.parent.mkdir(parents=True, exist_ok=True)
    for name, records in {
        "epa_profile": bundle["epa"],
        "chicago_monitor_coverage": bundle["chicago"],
        "purpleair_profile": bundle["live"]["pa_profile"],
        "purpleair_flags": bundle["live"].get("pa_flags", []),
        "purpleair_hours": bundle["live"]["pa_hours"],
        "airnow_profile": bundle["live"]["air_profile"],
        "airnow_pm25_stations": bundle["live"]["air_stations"],
    }.items():
        csv_write(output / (name + ".csv"), records)
    plot_all(bundle, output)
    cutoff = bundle["campaign"]["cutoff_utc"]
    captured = bundle["live"]["metadata"][0]["statement_at_utc"]
    status = (
        "The live campaign was still open at this observation cutoff."
        if utc(cutoff) < utc(bundle["campaign"]["stop_utc"])
        else "The observation cutoff is the scheduled campaign end."
    )
    ids = table(
        ["Snowflake dataset", "Query ID", "SQL SHA-256"],
        [
            [name, r["query_id"], r["sql_sha256"]]
            for name, r in bundle["queries"].items()
        ],
    )
    snapshot_arg = os.path.relpath(snapshot, ROOT)
    fence = chr(96) * 3
    reproduction = f"""## Reproduce and refresh

The aggregate [EDA snapshot]({link(snapshot, report)}) and its checksum preserve the inputs used to draw each new chart. The [EDA notebook]({link(ROOT / "analysis/eda/final_eda.ipynb", report)}) can regenerate the report without warehouse access.

{ids}

{fence}sh
.venv/bin/python -m analysis.eda.study --snapshot {snapshot_arg}
{fence}

To refresh the live sections after the campaign, allow the final GCS snapshots to load through Silver. Run S17 again with a new calibration snapshot, then run this study with --extract, --refresh-from pointing to this EDA snapshot, a new --snapshot path, --calibration-metrics pointing to the new S17 metrics, and --cutoff-utc {bundle["campaign"]["stop_utc"]}. The historical profile can be reused while the reconciled archive remains the same.
"""
    content = [
        "# Final exploratory data analysis",
        f"Live observations before **{local(cutoff)}**. Silver extraction **{local(captured)}**. {status}",
        archive_section(bundle, output, report),
        chicago_section(bundle, output, report),
        live_section(bundle, output, report),
        validation_section(bundle, output, report),
        decisions(bundle),
        reproduction,
    ]
    report.write_text("\n\n".join(content) + "\n")
