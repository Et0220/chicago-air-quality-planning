import json

from analysis.calibration import distance
from analysis.venue_mapping import OUTPUT, dimension_events, mappings, nearest


def test_historical_eligibility_and_exact_distance_boundaries():
    venue = {"venue_key": "park", "venue_name": "Park", "latitude": 0, "longitude": 0}
    near = {"source_id": "sparse", "latitude": 0, "longitude": 0.01, "paired_dates": 29}
    enough = {
        "source_id": "eligible",
        "latitude": 0,
        "longitude": 0.05,
        "paired_dates": 30,
    }
    cutoff = distance((0, 0), (0, 0.05))
    policy = {
        "primary_distance_km": cutoff,
        "maximum_distance_km": 10,
        "minimum_paired_dates": 30,
    }
    primary = nearest(venue, "epa", [near, enough], policy)
    assert primary["status"] == "primary" and primary["assigned_id"] == "eligible"
    policy["primary_distance_km"] = 5
    policy["maximum_distance_km"] = cutoff
    assert nearest(venue, "epa", [enough], policy)["status"] == "exploratory"
    policy["maximum_distance_km"] = cutoff - 0.001
    gap = nearest(venue, "epa", [enough], policy)
    assert gap["status"] == "coverage_gap_distance" and gap["assigned_id"] is None
    assert gap["nearest_id"] == "eligible" and gap["distance_km"] == cutoff


def test_frozen_venue_assignments_reconcile_with_committed_dimension():
    data = json.loads((OUTPUT / "source_snapshot.json").read_text())
    mapping = mappings(data)
    assert len(mapping) == 30
    events = list(dimension_events(data, mapping))
    evidence = json.loads((OUTPUT / "warehouse_verification.json").read_text())
    actual = {r["venue_key"]: r for r in evidence["warehouse"]["venues"]}
    assert len(events) == len(actual) == 10
    assert data["query_id"] == evidence["source_query_id"]
    for item in events:
        stored = actual[item["natural_key"]]
        assert stored["row_hash"] == item["row_hash"]
        assert stored["monitor_key"] == item["attributes"]["monitor_key"]
    jackson = next(e for e in events if e["natural_key"] == "jackson_park")
    attrs = jackson["attributes"]
    assert attrs["monitor_key"] is None
    assert attrs["coverage"]["epa"]["distance_km"] > 10
    assert attrs["coverage"]["purpleair"]["status"] == "exploratory"
