from warehouse.check_serving import orient
from warehouse.serving import prepare


def test_publication_retains_gaps_and_distinct_episode_membership():
    bundle = prepare()
    venues = {r["venue_key"]: r for r in bundle["venues"]}
    assert len(venues) == 10
    assert len(bundle["days"]) == bundle["release"]["shared_days"] * 5
    assert venues["jackson_park"]["epa_monitor_key"] is None
    assert venues["jackson_park"]["nearest_epa_distance_km"] > 10
    assert (
        venues["garfield_park"]["epa_distance_km"]
        != venues["douglass_park"]["epa_distance_km"]
    )
    assert (
        venues["garfield_park"]["series_representative"]
        == venues["douglass_park"]["series_representative"]
    )
    assert {r["venue_key"] for r in bundle["episodes"]} == {
        r["series_representative"]
        for r in venues.values()
        if r["series_representative"]
    }


def test_pair_orientation_flips_signed_metrics_and_swaps_quantiles():
    got = orient(
        {
            "venue_key": "a",
            "comparison_venue": "z",
            "mean": 3,
            "median": 2,
            "p25": -2,
            "p75": 7,
            "days_lower": 4,
            "days_higher": 6,
            "days_tied": 1,
        }
    )
    assert (got["venue_key"], got["comparison_venue_key"]) == ("z", "a")
    assert (got["mean"], got["median"], got["p25"], got["p75"]) == (-3, -2, -7, 2)
    assert (got["days_lower"], got["days_higher"], got["days_tied"]) == (6, 4, 1)
