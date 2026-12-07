"""Report actual post-QC denominators, reason counts and incremental coverage."""

import json
from datetime import UTC, datetime

from analysis.quality import ROOT, rows
from warehouse.connection import connect, environment
from warehouse.silver import config


def write_report(result):
    lines = [
        "# Data quality after Silver processing",
        "",
        f"Checked at {result['checked_at_utc']}. Regenerate with "
        "`.venv/bin/python -m analysis.silver_quality`.",
        "",
        "Counts describe the loaded scope. Raw backlog, source availability and "
        "hourly acceptance are different quantities. "
        "[Baseline source findings](eda_findings.md) retain the earlier snapshot.",
        "",
        "## Canonical PurpleAir reports",
        "",
        "| Cohort | Distinct reports | Usable reports | Sensors | Latest UTC report |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    for r in result["pa_reports"]:
        lines.append(
            f"| {r['cohort']} | {r['reports']:,} | {r['usable_reports']:,} "
            f"| {r['sensors']} | {r['latest_report']} |"
        )
    lines += [
        "",
        "Reasons can overlap. The denominator is distinct reports in that cohort, "
        "not retrieved rows. A usable trial report is not an accepted campaign hour.",
        "",
        "| Cohort | Rejection reason | Reports | Share |",
        "| --- | --- | ---: | ---: |",
    ]
    for r in result["pa_rejection_reasons"]:
        lines.append(
            f"| {r['cohort']} | {r['reason']} | {r['flagged_reports']:,} "
            f"| {r['fraction_of_reports']:.2%} |"
        )
    lines += [
        "",
        "## Campaign hourly coverage",
        "",
        "| UTC hour | Sensors | Unique reports | Valid reports | "
        "Valid response bins, min–max | Accepted sensors |",
        "| --- | ---: | ---: | ---: | --- | ---: |",
    ]
    for r in result["pa_campaign_hours"]:
        lines.append(
            f"| {r['observed_hour_utc']} | {r['sensors']} | {r['reports']} "
            f"| {r['valid_reports']} | {r['minimum_bins']}–{r['maximum_bins']} "
            f"| {r['eligible_sensors']} |"
        )
    lines += [
        "",
        "## Latest AirNow snapshot per UTC hour",
        "",
        "| Pollutant | Status | Station-hours | Usable concentrations | Usable AQI |",
        "| --- | --- | ---: | ---: | ---: |",
    ]
    for r in result["airnow_status"]:
        lines.append(
            f"| {r['pollutant']} | {r['observation_status']} "
            f"| {r['station_hours']:,} | {r['usable']:,} | {r['usable_aqi']:,} |"
        )
    lines += [
        "",
        "Full coverage, excluded-snapshot counts, commit identities and query IDs: "
        "[JSON evidence](../output/quality/silver.json). "
        "[Methods and limitations](purpleair_methods.md).",
        "",
    ]
    (ROOT / "docs/dq_report.md").write_text("\n".join(lines))


def main():
    environment()
    result = {"checked_at_utc": datetime.now(UTC).isoformat(), "query_ids": {}}
    queries = {
        "pa_reports": """SELECT cohort,COUNT(*) AS reports,
            COUNT_IF(is_usable) AS usable_reports,
            COUNT(DISTINCT sensor_id) AS sensors,MAX(report_ts_utc) AS latest_report
            FROM PA_REPORT GROUP BY 1 ORDER BY 1""",
        "pa_rejection_reasons": """WITH totals AS (
            SELECT cohort,COUNT(*) AS reports FROM PA_REPORT GROUP BY 1)
            SELECT p.cohort,f.value::VARCHAR AS reason,COUNT(*) AS flagged_reports,
            COUNT(*)/t.reports::DOUBLE AS fraction_of_reports
            FROM PA_REPORT p JOIN totals t USING(cohort),
            LATERAL FLATTEN(input=>p.quality_flags) f
            GROUP BY p.cohort,f.value,t.reports ORDER BY 1,2""",
        "pa_hours": """SELECT cohort,COUNT(*) AS hours,
            COUNT_IF(window_closed) AS closed_hours,
            COUNT_IF(is_eligible) AS eligible_hours,
            COUNT_IF(report_count=0) AS empty_hours,
            MIN(observed_hour_utc) AS first_hour,MAX(observed_hour_utc) AS last_hour
            FROM PA_HOURLY GROUP BY 1 ORDER BY 1""",
        "pa_campaign_hours": """SELECT observed_hour_utc,COUNT(*) AS sensors,
            SUM(report_count) AS reports,SUM(valid_report_count) AS valid_reports,
            MIN(valid_bins) AS minimum_bins,MAX(valid_bins) AS maximum_bins,
            COUNT_IF(is_eligible) AS eligible_sensors FROM PA_HOURLY
            WHERE cohort='campaign_3min' GROUP BY 1 ORDER BY 1""",
        "airnow_status": """SELECT pollutant,observation_status,
            COUNT(*) AS station_hours,COUNT_IF(concentration_usable) AS usable,
            COUNT_IF(aqi_usable) AS usable_aqi FROM AIRNOW_HOURLY
            GROUP BY 1,2 ORDER BY 1,2""",
        "airnow_coverage": """SELECT pollutant,COUNT(*) AS station_hours,
            COUNT(DISTINCT airnow_site_id) AS stations,
            COUNT(DISTINCT observed_hour_utc) AS distinct_hours,
            MIN(observed_hour_utc) AS first_hour,MAX(observed_hour_utc) AS last_hour
            FROM AIRNOW_HOURLY GROUP BY 1 ORDER BY 1""",
        "airnow_excluded_snapshots": """SELECT
            COUNT_IF(newer_excluded_snapshot) AS hours_with_newer_excluded_snapshot,
            SUM(excluded_snapshots) AS excluded_snapshots FROM AIRNOW_HOUR_STATUS""",
        "ledger": "SELECT * FROM PROCESSED_BATCH ORDER BY batch",
    }
    with connect(config()) as conn, conn.cursor() as cur:
        for key, query in queries.items():
            result[key] = rows(cur, query)
            result["query_ids"][key] = cur.sfqid
    path = ROOT / "output/quality/silver.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2, default=str) + "\n")
    write_report(result)
    print(json.dumps({"status": "profiled", "output": str(path)}))


if __name__ == "__main__":
    main()
