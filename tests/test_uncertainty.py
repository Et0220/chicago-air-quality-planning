import math

import numpy as np

from analysis.hourly_profile import pooled, profile, season_of
from analysis.uncertainty import (
    block_bootstrap_mean,
    compute,
    sign_test_p,
    summarize,
    wilcoxon_p,
)


def test_sign_test_matches_binomial():
    assert sign_test_p(5, 5) == 1.0
    assert math.isclose(sign_test_p(0, 10), 2 / 2**10)
    assert sign_test_p(0, 0) == 1.0


def test_wilcoxon_detects_shift_and_ignores_zero_difference():
    shifted = [-1.0 - 0.01 * i for i in range(40)]
    assert wilcoxon_p(shifted) < 0.001
    assert wilcoxon_p([0.0, 0.0]) == 1.0
    mixed = [1.0, -1.0, 2.0, -2.0, 3.0, -3.0]
    assert wilcoxon_p(mixed) > 0.9


def test_block_bootstrap_is_reproducible_and_brackets_the_mean():
    values = np.linspace(-3, 1, 60)
    a = block_bootstrap_mean(values, 7, 500, 1)
    b = block_bootstrap_mean(values, 7, 500, 1)
    assert np.array_equal(a, b)
    assert a.min() <= values.mean() <= a.max()


def test_summarize_counts_ties_like_the_contrast_rule():
    rows = [(f"2025-01-{d:02d}", v) for d, v in enumerate([-1, -2, 0, 1e-12, 3], 1)]
    result = summarize("park", rows, resamples=200)
    assert (result["days_lower"], result["days_higher"], result["days_tied"]) == (
        2,
        1,
        2,
    )
    assert result["ci95_low"] <= result["mean_diff"] <= result["ci95_high"]


def test_compute_uses_only_representative_venues():
    daily = [
        {"venue_key": "a", "local_date": "2025-01-01", "afternoon_minus_morning": "-1"},
        {"venue_key": "b", "local_date": "2025-01-01", "afternoon_minus_morning": "-1"},
    ]
    assert [r["venue_key"] for r in compute(daily, ["a"])] == ["a"]


def test_hourly_profile_filters_dates_and_series():
    hourly = [
        {
            "venue_key": "a",
            "monitor_key": "m",
            "local_date": "2025-01-01",
            "local_hour": 7,
            "pm25": 10.0,
        },
        {
            "venue_key": "a",
            "monitor_key": "m",
            "local_date": "2025-01-02",
            "local_hour": 7,
            "pm25": 20.0,
        },
        {
            "venue_key": "a",
            "monitor_key": "m",
            "local_date": "2025-01-03",
            "local_hour": 7,
            "pm25": 99.0,
        },
        {
            "venue_key": "b",
            "monitor_key": "m",
            "local_date": "2025-01-01",
            "local_hour": 7,
            "pm25": 99.0,
        },
    ]
    rows = profile(hourly, {"2025-01-01", "2025-01-02"}, {"a"})
    overall = [r for r in rows if r["season"] == "All"]
    assert len(overall) == 1 and overall[0]["mean"] == 15.0
    assert pooled(rows)[7] == 15.0
    assert season_of("2025-07-04") == "Summer"
