# S19 — Historical PM2.5 comparison on shared dates

The 5 selected parks had **411 shared Chicago dates** between **2025-02-01 and 2026-04-30**. Each date has at least two matched hourly readings per session at all 4 monitor series.

The lowest pooled mean was **8.28 µg/m³** for Marquette Park in the afternoon.

| Venue | EPA monitor | Distance | Morning mean | Afternoon mean | Afternoon − morning | Afternoon lower |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Portage Park | 17-031-0052-88101-03 | 1.71 km | 10.16 | 9.16 | -1.00 | 223/411 (54.3%) |
| Humboldt Park | 17-031-0057-88101-03 | 2.09 km | 10.54 | 9.50 | -1.04 | 225/411 (54.7%) |
| Garfield Park | 17-031-6005-88101-03 | 2.89 km | 10.46 | 8.87 | -1.59 | 245/411 (59.6%) |
| Douglass Park | 17-031-6005-88101-03 | 4.18 km | 10.46 | 8.87 | -1.59 | 245/411 (59.6%) |
| Marquette Park | 17-031-0076-88101-03 | 2.42 km | 9.33 | 8.28 | -1.05 | 242/411 (58.9%) |

**Garfield Park / Douglass Park share EPA monitor `17-031-6005-88101-03`.** Their input hourly values and source row hashes reconcile exactly. Each park retains its own distance. The seasonal figure, location contrasts, and episode totals use the shared series once.

Concentrations and differences are in µg/m³. Each session mean gives equal weight to each shared local date. Positive afternoon-minus-morning values indicate higher concentrations in the afternoon. Differences use unrounded daily means.

## Comparing locations on the same dates

Location differences compare the same session on each shared date. Each pair of monitor series appears once.

| Location A | Location B | Window | Days | Mean A − B | Median A − B | Days A lower | Tied |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Humboldt Park | Portage Park | Morning | 411 | +0.38 | +0.00 | 203 | 8 |
| Humboldt Park | Portage Park | Afternoon | 411 | +0.33 | +0.00 | 204 | 6 |
| Garfield Park / Douglass Park | Portage Park | Morning | 411 | +0.30 | -0.13 | 240 | 7 |
| Garfield Park / Douglass Park | Portage Park | Afternoon | 411 | -0.29 | -0.20 | 248 | 4 |
| Marquette Park | Portage Park | Morning | 411 | -0.83 | -0.37 | 241 | 5 |
| Marquette Park | Portage Park | Afternoon | 411 | -0.88 | -0.30 | 250 | 8 |
| Garfield Park / Douglass Park | Humboldt Park | Morning | 411 | -0.08 | -0.20 | 234 | 3 |
| Garfield Park / Douglass Park | Humboldt Park | Afternoon | 411 | -0.63 | -0.20 | 252 | 11 |
| Marquette Park | Humboldt Park | Morning | 411 | -1.21 | -0.47 | 253 | 3 |
| Marquette Park | Humboldt Park | Afternoon | 411 | -1.22 | -0.50 | 270 | 6 |
| Marquette Park | Garfield Park / Douglass Park | Morning | 411 | -1.13 | -0.27 | 227 | 3 |
| Marquette Park | Garfield Park / Douglass Park | Afternoon | 411 | -0.59 | -0.17 | 240 | 9 |

## Seasonal and day-type differences

![Seasonal PM2.5 distributions](../output/scheduling/primary/seasonal_pm25.png)

| Group | Venue | Days | Morning mean | Afternoon mean | Paired difference |
| --- | --- | ---: | ---: | ---: | ---: |
| Winter | Portage Park | 114 | 9.87 | 9.46 | -0.41 |
| Winter | Humboldt Park | 114 | 9.73 | 9.27 | -0.46 |
| Winter | Garfield Park / Douglass Park | 114 | 9.14 | 8.61 | -0.52 |
| Winter | Marquette Park | 114 | 10.03 | 9.15 | -0.87 |
| Spring | Portage Park | 123 | 7.64 | 6.73 | -0.91 |
| Spring | Humboldt Park | 123 | 7.45 | 6.56 | -0.88 |
| Spring | Garfield Park / Douglass Park | 123 | 8.44 | 6.80 | -1.64 |
| Spring | Marquette Park | 123 | 7.02 | 6.29 | -0.73 |
| Summer | Portage Park | 83 | 15.43 | 13.72 | -1.71 |
| Summer | Humboldt Park | 83 | 15.38 | 13.76 | -1.62 |
| Summer | Garfield Park / Douglass Park | 83 | 15.44 | 13.76 | -1.68 |
| Summer | Marquette Park | 83 | 12.09 | 10.60 | -1.49 |
| Fall | Portage Park | 91 | 9.11 | 7.91 | -1.20 |
| Fall | Humboldt Park | 91 | 11.31 | 9.86 | -1.45 |
| Fall | Garfield Park / Douglass Park | 91 | 10.31 | 7.53 | -2.78 |
| Fall | Marquette Park | 91 | 9.06 | 7.77 | -1.29 |
| Weekday | Portage Park | 293 | 10.79 | 9.58 | -1.21 |
| Weekday | Humboldt Park | 293 | 11.14 | 9.92 | -1.22 |
| Weekday | Garfield Park / Douglass Park | 293 | 11.17 | 9.27 | -1.91 |
| Weekday | Marquette Park | 293 | 9.86 | 8.68 | -1.18 |
| Weekend | Portage Park | 118 | 8.61 | 8.13 | -0.47 |
| Weekend | Humboldt Park | 118 | 9.04 | 8.46 | -0.58 |
| Weekend | Garfield Park / Douglass Park | 118 | 8.69 | 7.89 | -0.80 |
| Weekend | Marquette Park | 118 | 8.00 | 7.28 | -0.72 |

Meteorological seasons pool calendar dates by month. Weekdays are Monday through Friday, and weekends are Saturday and Sunday. The figure uses distributions of daily session means. The CSV contains quantiles and counts for each venue, season, day type and window.

## Coverage and sensitivity

Independent early/late window coverage supports 411 common-date candidates. Exact hourly overlap excludes 0 of those dates. Both windows have all three common hours on 408 dates.

| Venue | Independently eligible dates | Morning matched hours | Afternoon matched hours | Complete-window PM − AM |
| --- | ---: | ---: | ---: | ---: |
| Portage Park | 554 | 1231 | 1232 | -0.99 |
| Humboldt Park | 514 | 1231 | 1232 | -1.03 |
| Garfield Park | 454 | 1231 | 1232 | -1.57 |
| Douglass Park | 454 | 1231 | 1232 | -1.57 |
| Marquette Park | 446 | 1231 | 1232 | -1.03 |

The table reports the S18 assignment distance for each venue. The historical facts come from the same EPA 88101 monitor keys and rounded coordinates selected in S18. The distances describe proximity to each park point. The observations describe conditions at the monitors during this coverage period. Hourly readings from nearby days can be correlated.

## Consecutive hours above 35 µg/m³

Episodes use all available UTC hours on the same retained local dates, including hours outside the two sessions. A missing, excluded or non-elevated hour breaks a run. An episode touching missing data has a reported duration limited to the observed part.

| Venue | Observed / possible hours | Episodes | Elevated hours | Longest episode (hours) | Episodes next to missing data |
| --- | ---: | ---: | ---: | ---: | ---: |
| Portage Park | 9,827 / 9,863 | 28 | 176 | 36 | 2 |
| Humboldt Park | 9,827 / 9,863 | 40 | 186 | 36 | 3 |
| Garfield Park / Douglass Park | 9,830 / 9,863 | 29 | 162 | 36 | 0 |
| Marquette Park | 9,844 / 9,863 | 24 | 107 | 32 | 0 |

Independent Snowflake SQL reproduced starts, ends, durations and peaks for all 121 episodes. [Episode verification](../output/scheduling/primary/episode_verification.json).

## PM2.5 through the day

![Hour-of-day PM2.5 on the retained dates](../output/scheduling/primary/hourly_profile.png)

Hourly means and medians on the same retained dates, one line per distinct monitor series, with the two class windows shaded. Averaged across series, the morning window (06:00–09:00) averages 10.12 µg/m³ and the afternoon window (16:00–19:00) 8.95 µg/m³. The lowest hour is 16:00 (8.85) and the highest is 22:00 (10.55). The mean is above the median in 24 of 24 hours, so a few smoky hours pull the mean up. The highest reading on these dates, 778.3 µg/m³ at 22:00 on 2025-07-04, falls outside both class windows. Without 2025-07-04 the pooled mean at 22:00 falls from 10.55 to 9.62 and the highest hour moves to 07:00. The date and hour fit Independence Day evening fireworks (not confirmed from a source), which would explain the late-evening rise in the summer line.

[Hourly profile data](../output/scheduling/primary/hourly_profile.csv) · [PDF](../output/scheduling/primary/hourly_profile.pdf)


## How certain is the afternoon advantage?

Afternoon minus morning, paired by date. Negative values mean the afternoon was cleaner. The 95% interval is a moving-block bootstrap (7-day blocks, 10,000 resamples, seed fixed), because neighbouring days are correlated. The sign test and the Wilcoxon signed-rank test are two-sided, with tied days excluded. Each distinct monitor series is counted once.

| Monitor series | Days | Mean (µg/m³) | 95% interval | Median | Afternoon lower / higher | Sign test p | Wilcoxon p |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| Portage Park | 411 | -1.00 | -1.48 to -0.50 | -0.27 | 223 / 185 | 0.067 | <0.001 |
| Humboldt Park | 411 | -1.04 | -1.53 to -0.54 | -0.37 | 225 / 184 | 0.048 | <0.001 |
| Garfield Park / Douglass Park | 411 | -1.59 | -2.25 to -0.99 | -0.73 | 245 / 165 | <0.001 | <0.001 |
| Marquette Park | 411 | -1.05 | -1.52 to -0.59 | -0.50 | 242 / 167 | <0.001 | <0.001 |

The interval excludes zero for 4 of 4 monitor series and the Wilcoxon test is below 0.05 for 4 of 4, so the lower afternoon mean is not just sampling noise. The sign test, which looks only at the share of days, is below 0.05 for 3 of 4; the afternoon is cleaner on 54% to 60% of days. The median gap is smaller than the mean, because a few smoky days pull the mean down. Read the result as a tendency across the season, not a guarantee for one class.


## Reproduction

The frozen Snowflake query `01c8e067-010a-375c-0013-ceb200034636` returned the hourly facts, the SQL matched windows, and the archive commit ledger at 2026-12-05 23:03:41.845 UTC. Python independently verified all 4,110 venue/date/window counts and means against those SQL results. The snapshot retains both the S18 mapping hash and the warehouse commit identities.

Use Python 3.15 with the project analysis extra to replay the snapshot offline.

```sh
.venv/bin/python -m analysis.scheduling
```

[Source snapshot](../output/scheduling/primary/snapshot.json.gz) · [Monitor membership](../output/scheduling/primary/monitor_membership.csv) · [Daily window pairs](../output/scheduling/primary/daily.csv) · [Distributions](../output/scheduling/primary/distributions.csv) · [Paired differences](../output/scheduling/primary/contrasts.csv) · [Complete-window results](../output/scheduling/primary/complete_contrasts.csv) · [Episodes](../output/scheduling/primary/episodes.csv) · [Uncertainty](../output/scheduling/primary/uncertainty.csv) · [Notebook](../analysis/scheduling.ipynb).
