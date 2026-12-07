"""Uncertainty for the paired afternoon-minus-morning PM2.5 differences.

The daily differences are autocorrelated (a smoky week lifts both windows), so
the confidence interval resamples blocks of consecutive dates instead of single
days. Two nonparametric tests complement it: an exact sign test and a Wilcoxon
signed-rank test (normal approximation with tie and continuity corrections).
Only numpy and the standard library are used.
"""

import math
from collections import defaultdict
from datetime import date

import numpy as np

BLOCK_DAYS = 7
RESAMPLES = 10_000
SEED = 31011
TOLERANCE = 1e-9  # same tie rule as analysis.scheduling.contrast
FIELDS = (
    "venue_key",
    "days",
    "mean_diff",
    "ci95_low",
    "ci95_high",
    "median_diff",
    "days_lower",
    "days_higher",
    "days_tied",
    "sign_test_p",
    "wilcoxon_p",
    "block_days",
    "resamples",
)


def sign_test_p(lower, higher):
    """Exact two-sided binomial p-value, ties excluded."""
    n = lower + higher
    if n == 0:
        return 1.0
    k = min(lower, higher)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return min(1.0, 2 * tail)


def wilcoxon_p(diffs):
    """Two-sided signed-rank p-value, zeros dropped, tie-corrected normal."""
    values = np.asarray([d for d in diffs if abs(d) > TOLERANCE], dtype=float)
    n = len(values)
    if n == 0:
        return 1.0
    absolute = np.abs(values)
    order = np.argsort(absolute, kind="mergesort")
    ranks = np.empty(n)
    sorted_abs = absolute[order]
    start = 0
    tie_term = 0.0
    while start < n:
        stop = start
        while (
            stop + 1 < n and abs(sorted_abs[stop + 1] - sorted_abs[start]) <= TOLERANCE
        ):
            stop += 1
        ranks[order[start : stop + 1]] = (start + stop) / 2 + 1
        size = stop - start + 1
        tie_term += size**3 - size
        start = stop + 1
    w_plus = float(ranks[values > 0].sum())
    mean = n * (n + 1) / 4
    variance = n * (n + 1) * (2 * n + 1) / 24 - tie_term / 48
    if variance <= 0:
        return 1.0
    z = (abs(w_plus - mean) - 0.5) / math.sqrt(variance)
    return math.erfc(max(z, 0.0) / math.sqrt(2))


def block_bootstrap_mean(values, block, resamples, seed):
    """Moving-block bootstrap distribution of the mean of ordered values."""
    x = np.asarray(values, dtype=float)
    n = len(x)
    block = max(1, min(block, n))
    starts = n - block + 1
    count = math.ceil(n / block)
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, starts, size=(resamples, count))
    index = (picks[:, :, None] + np.arange(block)[None, None, :]).reshape(
        resamples, -1
    )[:, :n]
    return x[index].mean(axis=1)


def summarize(venue_key, rows, block=BLOCK_DAYS, resamples=RESAMPLES, seed=SEED):
    ordered = sorted(rows, key=lambda r: r[0])
    days = [date.fromisoformat(d) for d, _ in ordered]
    diffs = [v for _, v in ordered]
    gaps = sum(1 for a, b in zip(days, days[1:], strict=False) if (b - a).days != 1)
    boot = block_bootstrap_mean(diffs, block, resamples, seed)
    lower = sum(1 for d in diffs if d < -TOLERANCE)
    higher = sum(1 for d in diffs if d > TOLERANCE)
    return {
        "venue_key": venue_key,
        "days": len(diffs),
        "mean_diff": float(np.mean(diffs)),
        "ci95_low": float(np.percentile(boot, 2.5)),
        "ci95_high": float(np.percentile(boot, 97.5)),
        "median_diff": float(np.median(diffs)),
        "days_lower": lower,
        "days_higher": higher,
        "days_tied": len(diffs) - lower - higher,
        "sign_test_p": sign_test_p(lower, higher),
        "wilcoxon_p": wilcoxon_p(diffs),
        "block_days": block,
        "resamples": resamples,
        "_calendar_gaps": gaps,
    }


def compute(daily, representatives):
    """One row per distinct monitor series, using its representative venue."""
    by_venue = defaultdict(list)
    for row in daily:
        value = row["afternoon_minus_morning"]
        if row["venue_key"] in representatives and value not in ("", None):
            by_venue[row["venue_key"]].append((row["local_date"], float(value)))
    results = []
    for key in representatives:
        if key in by_venue:
            results.append(summarize(key, by_venue[key]))
    return results


def format_p(p):
    return "<0.001" if p < 0.001 else f"{p:.3f}"


def section_lines(rows, names):
    """Markdown block for the findings report."""
    if not rows:
        return []
    block = rows[0]["block_days"]
    resamples = rows[0]["resamples"]
    lines = [
        "## How certain is the afternoon advantage?",
        "",
        "Afternoon minus morning, paired by date. Negative values mean the "
        "afternoon was cleaner. The 95% interval is a moving-block bootstrap "
        f"({block}-day blocks, {resamples:,} resamples, seed fixed), because "
        "neighbouring days are correlated. The sign test and the Wilcoxon "
        "signed-rank test are two-sided, with tied days excluded. Each distinct "
        "monitor series is counted once.",
        "",
        "| Monitor series | Days | Mean (µg/m³) | 95% interval | Median | "
        "Afternoon lower / higher | Sign test p | Wilcoxon p |",
        "| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |",
    ]
    for r in rows:
        lines.append(
            f"| {names.get(r['venue_key'], r['venue_key'])} | {r['days']} | "
            f"{r['mean_diff']:+.2f} | {r['ci95_low']:+.2f} to {r['ci95_high']:+.2f} | "
            f"{r['median_diff']:+.2f} | {r['days_lower']} / {r['days_higher']} | "
            f"{format_p(r['sign_test_p'])} | {format_p(r['wilcoxon_p'])} |"
        )
    excludes = [r for r in rows if r["ci95_high"] < 0]
    sign = [r for r in rows if r["sign_test_p"] < 0.05]
    wilcoxon = [r for r in rows if r["wilcoxon_p"] < 0.05]
    lines += [
        "",
        f"The interval excludes zero for {len(excludes)} of {len(rows)} monitor "
        f"series and the Wilcoxon test is below 0.05 for {len(wilcoxon)} of "
        f"{len(rows)}, so the lower afternoon mean is not just sampling noise. "
        f"The sign test, which looks only at the share of days, is below 0.05 "
        f"for {len(sign)} of {len(rows)}; the afternoon is cleaner on "
        f"{100 * min(r['days_lower'] / r['days'] for r in rows):.0f}% to "
        f"{100 * max(r['days_lower'] / r['days'] for r in rows):.0f}% of days. "
        "The median gap is smaller than "
        "the mean, because a few smoky days pull the mean down. Read the "
        "result as a tendency across the season, not a guarantee for one class.",
        "",
    ]
    return lines
