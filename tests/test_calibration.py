import copy
import gzip

import pytest

from analysis.calibration import (
    distance,
    encoded,
    evaluate,
    hour,
    load_snapshot,
    matches,
    metric,
    reference_hours,
    sha,
    split_for,
    validate_policy,
)


@pytest.fixture
def bundle():
    policy = {
        "start_utc": "2026-12-04T21:00:00Z",
        "end_utc": "2026-12-10T06:00:00Z",
        "holdout_start_utc": "2026-12-05T00:00:00Z",
        "split_timezone": "UTC",
        "local_adjustment": "disabled",
        "sensor_ids": [1, 2],
        "primary_km": 5,
        "exploratory_km": 10,
        "reference_minimum_baseline_hours": 1,
        "maximum_coordinate_drift_km": 0.2,
    }
    sensors = [{"sensor_id": i, "latitude": 0, "longitude": i * 0.01} for i in (1, 2)]
    refs = [
        {
            "site_id": site,
            "site_name": site,
            "latitude": 0,
            "longitude": lon,
            "hours": ["2026-11-01T00:00:00Z"],
            "valid_pm25_hours": 1,
            "in_study_counties": True,
        }
        for site, lon in (("A", 0), ("B", 0.08))
    ]
    tables = {"pa_hours": [], "pa_reports": [], "airnow_hours": [], "ledger": []}
    for t in ("2026-12-04T23:00:00Z", "2026-12-05T00:00:00Z"):
        for s in sensors:
            key = f"{s['sensor_id']}:{t}"
            tables["pa_hours"].append(
                {
                    "sensor_id": s["sensor_id"],
                    "observed_hour_utc": t,
                    "row_hash": key,
                    "is_eligible": True,
                    "window_closed": True,
                    "source_record_ids": [key],
                    "valid_report_count": 1,
                    "pm25_cf1_mean": 20,
                    "pm25_corrected": 12,
                    "humidity_mean": 50,
                    "method_version": "silver-test",
                }
            )
            tables["pa_reports"].append(
                {**s, "source_record_id": key, "report_ts_utc": t, "is_usable": True}
            )
        for r in refs:
            tables["airnow_hours"].append(
                {
                    "airnow_site_id": r["site_id"],
                    "observed_hour_utc": t,
                    "latitude": r["latitude"],
                    "longitude": r["longitude"],
                    "concentration_usable": True,
                    "is_withdrawn": False,
                    "observation_status": "present",
                    "is_in_study_area": True,
                    "country_code": "US",
                    "unit_standard": "ug/m3",
                    "pollutant": "PM25",
                    "concentration_standard": 10,
                    "row_hash": t,
                    "source_snapshot_id": t,
                    "source_record_id": t,
                    "source_retrieved_at_utc": t,
                    "method_version": "silver-test",
                }
            )
    return {
        "format_version": 1,
        "policy": policy,
        "sensors": sensors,
        "references": refs,
        "tables": tables,
    }


def test_holdout_values_cannot_change_mapping_split_or_training_metrics(bundle):
    original = evaluate(bundle)
    changed = copy.deepcopy(bundle)
    for r in changed["tables"]["airnow_hours"]:
        if split_for(r["observed_hour_utc"], bundle["policy"]) == "holdout":
            r["concentration_standard"] = 9999
    for r in changed["tables"]["pa_hours"]:
        if split_for(r["observed_hour_utc"], bundle["policy"]) == "holdout":
            r["pm25_cf1_mean"], r["pm25_corrected"] = 300, -12
    new = evaluate(changed)
    assert new["matches"] == original["matches"]
    assert [(r["sensor_id"], r["hour_utc"], r["split"]) for r in new["pairs"]] == [
        (r["sensor_id"], r["hour_utc"], r["split"]) for r in original["pairs"]
    ]
    assert [m for m in new["metrics"] if m["split"] == "train"] == [
        m for m in original["metrics"] if m["split"] == "train"
    ]


def test_date_split_keeps_all_sensors_of_reference_hour_together(bundle):
    result = evaluate(bundle)
    train = {r["hour_utc"][:10] for r in result["pairs"] if r["split"] == "train"}
    holdout = {r["hour_utc"][:10] for r in result["pairs"] if r["split"] == "holdout"}
    assert train.isdisjoint(holdout)
    assert train == {"2026-12-04"} and holdout == {"2026-12-05"}
    assert split_for("2026-12-04T18:00:00-06:00", bundle["policy"]) == "holdout"
    bad = result["pairs"][:2]
    bad[0]["split"] = "holdout"
    with pytest.raises(ValueError, match="boundary"):
        reference_hours(bad)


def test_reference_hour_weighting_and_known_errors(bundle):
    result = evaluate(bundle)
    assert len(result["pairs"]) == 4
    assert len(result["reference_hours"]) == 2
    m = metric(result["reference_hours"])
    assert (m["raw_bias"], m["raw_mae"], m["raw_rmse"]) == (10, 10, 10)
    assert m["corrected_mae"] == 2 and m["mae_reduction_percent"] == 80
    rows = [
        dict(result["pairs"][0], raw=0, corrected=8),
        dict(result["pairs"][1], raw=20, corrected=12),
    ]
    assert metric(rows)["raw_mae"] == 10
    assert metric(reference_hours(rows))["raw_mae"] == 0


def test_nearest_tie_distance_limits_and_unmatched(bundle):
    # Tied locations choose the stable source ID, independent of input order.
    bundle["references"][1]["longitude"] = 0
    bundle["references"].reverse()
    assert matches(bundle)[0]["site_id"] == "A"
    d = distance((0, 0), (0, 0.01))
    bundle["policy"]["primary_km"] = d
    assert matches(bundle)[0]["stratum"] == "primary"
    bundle["policy"]["primary_km"] = d - 0.00001
    assert matches(bundle)[0]["stratum"] == "exploratory"
    bundle["policy"]["exploratory_km"] = d
    assert matches(bundle)[0]["site_id"] == "A"
    bundle["policy"]["exploratory_km"] = d - 0.000001
    assert matches(bundle)[0]["site_id"] is None
    assert matches(bundle)[0]["match_status"] == "outside_distance_limit"


@pytest.mark.parametrize(
    "status", ["blank_slot", "aqi_only", "withdrawn_value", "site_absent"]
)
def test_missing_reference_never_falls_back_to_other_station_or_revision(
    bundle, status
):
    for r in bundle["tables"]["airnow_hours"]:
        if r["airnow_site_id"] == "A":
            r.update(
                observation_status=status,
                concentration_usable=False,
                concentration_standard=None,
                aqi=42,
            )
    result = evaluate(bundle)
    assert not result["pairs"]
    assert result["funnel"] == {"airnow_" + status: 4}
    assert {m["site_id"] for m in result["matches"]} == {"A"}


def test_same_hour_only_no_interpolation(bundle):
    bundle["tables"]["airnow_hours"] = [
        r
        for r in bundle["tables"]["airnow_hours"]
        if r["observed_hour_utc"] != "2026-12-05T00:00:00Z"
    ]
    result = evaluate(bundle)
    assert result["funnel"] == {"airnow_missing_hour": 2, "paired": 2}
    assert {r["split"] for r in result["pairs"]} == {"train"}


@pytest.mark.parametrize(
    "table,field,value,reason",
    [
        ("pa_reports", "latitude", None, "pa_missing_coordinate"),
        ("pa_reports", "longitude", 1, "pa_coordinate_drift"),
        ("airnow_hours", "longitude", 1, "airnow_coordinate_drift"),
        ("airnow_hours", "latitude", None, "airnow_missing_coordinate"),
        ("airnow_hours", "unit_standard", "ppm", "airnow_invalid_scope_or_unit"),
        ("pa_hours", "is_eligible", False, "pa_ineligible"),
        ("pa_hours", "window_closed", False, "pa_open_hour"),
    ],
)
def test_qc_and_coordinate_exclusions(bundle, table, field, value, reason):
    for r in bundle["tables"][table]:
        r[field] = value
    result = evaluate(bundle)
    assert not result["pairs"]
    assert result["funnel"] == {reason: 4}


def test_hour_actual_distance_must_remain_in_fixed_stratum(bundle):
    bundle["policy"]["primary_km"] = distance((0, 0), (0, 0.01))
    for r in bundle["tables"]["pa_reports"]:
        if r["sensor_id"] == 1:
            r["longitude"] += 0.0001  # Under 200 m, but beyond fixed primary radius.
    assert evaluate(bundle)["funnel"]["hour_outside_fixed_distance_stratum"] == 2


def test_negative_corrected_not_clipped_and_same_pair_comparison(bundle):
    for r in bundle["tables"]["pa_hours"]:
        r["pm25_corrected"] = -2
        r["raw_mean_all_reports"] = 10000  # Must not be used as the baseline.
    r = evaluate(bundle)
    m = metric(r["pairs"])
    assert m["corrected_mae"] == 12 and m["raw_mae"] == 10
    assert m["mae_reduction"] == -2


def test_fail_closed_duplicate_keys_and_broken_lineage(bundle):
    bad = copy.deepcopy(bundle)
    bad["tables"]["airnow_hours"].append(bad["tables"]["airnow_hours"][0])
    with pytest.raises(ValueError, match="Duplicate"):
        evaluate(bad)
    bundle["tables"]["pa_hours"][0]["source_record_ids"] = ["missing"]
    with pytest.raises(ValueError, match="lineage"):
        evaluate(bundle)


def test_reference_eligibility_cannot_look_into_campaign(bundle):
    bundle["references"][0]["hours"] = ["2026-12-05T00:00:00Z"]
    with pytest.raises(ValueError, match="pre-campaign"):
        validate_policy(bundle)


def test_empty_no_false_performance_claim(bundle):
    bundle["references"] = []
    result = evaluate(bundle)
    assert not result["pairs"]
    assert all(m["raw_mae"] is None and m["n"] == 0 for m in result["metrics"])
    assert result["funnel"] == {"no_eligible_reference": 4}


@pytest.mark.parametrize(
    "field,value", [("in_study_counties", False), ("valid_pm25_hours", 0)]
)
def test_nearest_ineligible_reference_is_not_selected(bundle, field, value):
    bundle["references"][0][field] = value
    assert {m["site_id"] for m in matches(bundle)} == {"B"}


def test_duplicate_hourly_contributor_is_rejected(bundle):
    h = bundle["tables"]["pa_hours"][0]
    h["source_record_ids"] *= 2
    h["valid_report_count"] = 2
    with pytest.raises(ValueError, match="contributor"):
        evaluate(bundle)


def test_timestamp_and_snapshot_integrity(bundle, tmp_path):
    assert hour("2026-12-05 00:00:00.000") == "2026-12-05T00:00:00+00:00"
    with pytest.raises(ValueError, match="exact UTC"):
        hour("2026-12-05T00:01:00Z")
    path = tmp_path / "snapshot.json.gz"
    data = gzip.compress(encoded(bundle), mtime=0)
    path.write_bytes(data)
    path.with_suffix(".gz.sha256").write_text(sha(data))
    assert evaluate(load_snapshot(path)[0]) == evaluate(bundle)
    path.write_bytes(data + b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        load_snapshot(path)
