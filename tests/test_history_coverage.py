"""Staged-but-unloaded years must never appear as completed warehouse coverage."""

from analysis.history_coverage import reconcile_coverage


def report():
    return {
        "years": {
            year: {"catalog_rows": 10, "staged_rows": 10} for year in [2024, 2025, 2026]
        },
        "mismatches": [],
        "curated_commits": {
            2026: {
                "batch": "batch",
                "generation": "1",
                "rows": 9,
                "input_rows": 10,
                "rejected_rows": 1,
                "duplicate_rows": 0,
                "pollutants": {"88101": 9},
            }
        },
        "warehouse_commits": [
            {
                "year": 2026,
                "row_count": 9,
                "s12_batch": "batch",
                "commit_generation": "1",
            }
        ],
        "warehouse_by_year_pollutant": [
            {"year": 2026, "parameter_code": "88101", "row_count": 9}
        ],
    }


def test_unloaded_catalog_years_are_not_promoted_by_zero_count_lookup():
    result = reconcile_coverage(report())
    assert result["status"] == "verified_partial"
    assert result["loaded_years"] == [2026]
    assert result["remaining_years"] == [2024, 2025]
    assert result["catalog_rows"] == 30 and result["loaded_rows"] == 9
    assert result["years"][2024]["loaded_rows"] == 0


def test_matching_total_cannot_hide_wrong_pollutant():
    data = report()
    data["warehouse_by_year_pollutant"][0]["parameter_code"] = "88502"
    result = reconcile_coverage(data)
    assert result["status"] == "mismatch"
    assert result["reconciliation_errors"]


def test_internally_consistent_commit_cannot_hide_missing_source_rows():
    data = report()
    data["curated_commits"][2026].update(input_rows=9, rejected_rows=0)
    result = reconcile_coverage(data)
    assert result["status"] == "mismatch"
