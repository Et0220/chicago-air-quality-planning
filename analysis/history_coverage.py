"""Compare the national catalog, live GCS staging and warehouse year ledgers."""

import argparse
import base64
import csv
import json
from collections import defaultdict
from datetime import UTC, datetime

from google.cloud import storage

from analysis.quality import ROOT, rows
from spark.cloud_epa import save, selected_sources
from warehouse.connection import connect, environment, settings


def check_unique_keys(cur):
    """UTC-year slices cover every key, including cross-archive-year collisions."""
    years = cur.execute(
        "SELECT DISTINCT YEAR(observed_hour_utc) FROM FACT_EPA_HOURLY "
        "WHERE observed_hour_utc IS NOT NULL ORDER BY 1"
    ).fetchall()
    checks = []
    for (year,) in years:
        duplicates = cur.execute(
            """SELECT COUNT(*) FROM (SELECT monitor_key,observed_hour_utc
            FROM FACT_EPA_HOURLY WHERE observed_hour_utc >= %s::TIMESTAMP_NTZ
            AND observed_hour_utc < %s::TIMESTAMP_NTZ
            GROUP BY 1,2 HAVING COUNT(*) > 1)""",
            (f"{year:04d}-01-01", f"{year + 1:04d}-01-01"),
        ).fetchone()[0]
        checks.append(
            {"utc_year": year, "duplicate_keys": duplicates, "query_id": cur.sfqid}
        )
    return checks


def reconcile_coverage(report):
    commits = report["curated_commits"]
    years = report["years"]
    mismatches = report["mismatches"]
    # Keep missing years absent: reading their counts must not create entries.
    loaded = {}
    loaded_pollutants = defaultdict(dict)
    for r in report["warehouse_by_year_pollutant"]:
        loaded[r["year"]] = loaded.get(r["year"], 0) + r["row_count"]
        loaded_pollutants[r["year"]][r["parameter_code"]] = r["row_count"]
    ledger = {r["year"]: r for r in report["warehouse_commits"]}
    reconciliation_errors = []
    for year in set(loaded) | set(ledger):
        commit = commits.get(year)
        entry = ledger.get(year)
        if not commit or not entry:
            reconciliation_errors.append(f"{year}: missing curated or warehouse ledger")
            continue
        if not (
            loaded_pollutants[year] == commit["pollutants"]
            and loaded.get(year, 0) == entry["row_count"] == commit["rows"]
            and entry["s12_batch"] == commit["batch"]
            and entry["commit_generation"] == commit["generation"]
            and commit["input_rows"]
            == report["years"][year]["staged_rows"]
            == report["years"][year]["catalog_rows"]
            and commit["input_rows"]
            == commit["rows"] + commit["rejected_rows"] + commit["duplicate_rows"]
        ):
            reconciliation_errors.append(f"{year}: source/commit/warehouse mismatch")
    for year, r in report["years"].items():
        r.update(
            curated_rows=commits.get(year, {}).get("rows", 0),
            loaded_rows=loaded.get(year, 0),
        )
    report["catalog_rows"] = sum(r["catalog_rows"] for r in report["years"].values())
    report["loaded_rows"] = sum(loaded.values())
    report["reconciliation_errors"] = reconciliation_errors
    report["loaded_years"] = sorted(loaded)
    report["remaining_years"] = sorted(set(years) - set(loaded))
    report["status"] = (
        "mismatch"
        if mismatches or reconciliation_errors
        else "verified_partial"
        if report["remaining_years"]
        else "verified"
    )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="output/history/coverage_after.json")
    parser.add_argument("--final", action="store_true")
    args = parser.parse_args()
    environment()
    cfg = settings()
    staged = json.loads((ROOT / "output/epa/stage_verification.json").read_text())
    with (ROOT / "output/epa/manifest.csv").open() as stream:
        catalog = list(csv.DictReader(stream))
    years = sorted({int(r["year"]) for r in catalog})
    report = {"checked_at_utc": datetime.now(UTC).isoformat(), "years": {}}
    with storage.Client(project=cfg["project"]) as client:
        objects = {
            f"gs://{cfg['bucket']}/{b.name}": b
            for b in client.list_blobs(cfg["bucket"], prefix="staging/epa/")
            if b.name.endswith(".csv")
        }
        mismatches = []
        for year in years:
            selected = selected_sources(staged, catalog, year)
            report["years"][year] = {
                "staged_files": len(selected),
                "catalog_rows": sum(r["listed_rows"] for r in selected),
                "staged_rows": sum(r["staged_rows"] for r in selected),
                "csv_bytes": sum(r["csv_bytes"] for r in selected),
            }
            for r in selected:
                b = objects.get(r["stage_uri"])
                m = (b.metadata or {}) if b else {}
                if b is None or not all(
                    [
                        str(b.generation) == r["stage_generation"],
                        b.size == r["csv_bytes"],
                        base64.b64decode(b.md5_hash).hex() == r["csv_md5"],
                        m.get("csv_rows") == str(r["staged_rows"]),
                        m.get("source_generation") == r["raw_generation"],
                        m.get("source_uri") == r["raw_uri"],
                    ]
                ):
                    mismatches.append(r["stage_uri"])
        report["current_staged_objects"] = len(objects)
        report["mismatches"] = mismatches
        commits = {}
        expected_files = []
        for b in client.list_blobs(cfg["bucket"], prefix=cfg["prefix"] + "/_commits/"):
            if b.name.endswith(".json"):
                c = json.loads(b.download_as_bytes(if_generation_match=b.generation))
                commits[int(c["year"])] = {
                    "batch": c["batch"],
                    "generation": str(b.generation),
                    "rows": sum(s["output_rows"] for s in c["sources"]),
                    "input_rows": sum(s["input_rows"] for s in c["sources"]),
                    "rejected_rows": sum(s["rejected_rows"] for s in c["sources"]),
                    "duplicate_rows": sum(s["duplicate_rows"] for s in c["sources"]),
                    "pollutants": {p["pollutant"]: p["rows"] for p in c["pollutants"]},
                }
                if args.final:
                    expected_files.extend(
                        (c["year"], f["uri"], f["generation"], f["bytes"], f["md5"])
                        for f in c["files"]
                    )
        report["curated_commits"] = commits
    with connect(cfg) as conn, conn.cursor() as cur:
        report["warehouse_commits"] = rows(cur, "SELECT * FROM WAREHOUSE_COMMIT")
        report["warehouse_by_year_pollutant"] = rows(
            cur,
            """SELECT year,parameter_code,COUNT(*) AS row_count,
            MIN(observed_at_utc) AS first_sample,MAX(observed_at_utc) AS last_sample
            FROM FACT_EPA_HOURLY GROUP BY 1,2 ORDER BY 1,2""",
        )
        report["chicago_by_month_pollutant"] = rows(
            cur,
            """SELECT year,parameter_code,
            DATE_TRUNC('MONTH',chicago_local_date) AS chicago_month,
            COUNT(*) AS row_count,COUNT(DISTINCT monitor_key) AS monitors,
            COUNT_IF(measurement_standard >= 0 AND is_hour_aligned
                AND NOT pm25_advisory_superseded) AS eligible_rows,
            COUNT_IF(measurement_standard < 0) AS negative_rows,
            COUNT_IF(NOT is_hour_aligned) AS non_hour_aligned_rows,
            COUNT_IF(pm25_advisory_superseded) AS advisory_rows
            FROM CHICAGO_EPA_HOURLY GROUP BY 1,2,3 ORDER BY 1,2,3""",
        )
        if args.final:
            actual_files = cur.execute(
                "SELECT year,uri,generation,bytes,md5 FROM WAREHOUSE_LOAD_FILE "
                "ORDER BY year,uri"
            ).fetchall()
            unique_checks = check_unique_keys(cur)
            report["final_checks"] = {
                "file_ledger_matches": actual_files == sorted(expected_files),
                "committed_files": len(expected_files),
                "loaded_files": len(actual_files),
                "duplicate_monitor_hour_keys": sum(
                    c["duplicate_keys"] for c in unique_checks
                ),
                "unique_key_checks_by_utc_year": unique_checks,
                "null_monitor_hour_rows": cur.execute(
                    """SELECT COUNT(*) FROM FACT_EPA_HOURLY
                    WHERE monitor_key IS NULL OR observed_hour_utc IS NULL"""
                ).fetchone()[0],
                "wrong_fact_lineage_rows": cur.execute(
                    """SELECT COUNT(*) FROM FACT_EPA_HOURLY f
                    LEFT JOIN WAREHOUSE_COMMIT c ON f.year=c.year
                    WHERE c.year IS NULL OR f.s12_batch IS NULL
                    OR f.commit_generation IS NULL OR f.s12_batch <> c.s12_batch
                    OR f.commit_generation <> c.commit_generation"""
                ).fetchone()[0],
            }
    reconcile_coverage(report)
    if args.final:
        checks = report["final_checks"]
        if (
            report["remaining_years"]
            or not checks["file_ledger_matches"]
            or checks["duplicate_monitor_hour_keys"]
            or checks["null_monitor_hour_rows"]
            or checks["wrong_fact_lineage_rows"]
        ):
            report["status"] = "mismatch"
    # Timestamps and Snowflake decimal types are serialized without losing their text.
    save(
        ROOT / args.output,
        json.loads(json.dumps(report, default=str)),
    )
    print(
        json.dumps(
            {
                k: report[k]
                for k in [
                    "status",
                    "current_staged_objects",
                    "catalog_rows",
                    "loaded_rows",
                    "loaded_years",
                    "remaining_years",
                    "mismatches",
                    "reconciliation_errors",
                ]
            }
        )
    )
    if report["status"] == "mismatch":
        raise ValueError("History reconciliation failed; inspect the saved report")


if __name__ == "__main__":
    main()
