# S19 — Historical PM2.5 comparison on shared dates

Portage Park and Humboldt Park had **494 shared Chicago dates** between **2024-12-03 and 2026-04-30**. Each date has at least two matched hourly readings per session at both monitors.

The lowest pooled mean was **9.02 µg/m³** for Portage Park in the afternoon.

| Venue | EPA monitor | Distance | Morning mean | Afternoon mean | Afternoon − morning | Afternoon lower |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Portage Park | 17-031-0052-88101-03 | 1.71 km | 10.06 | 9.02 | -1.05 | 273/494 (55.3%) |
| Humboldt Park | 17-031-0057-88101-03 | 2.09 km | 10.43 | 9.30 | -1.12 | 275/494 (55.7%) |

Concentrations and differences are in µg/m³. Each session mean gives equal weight to each shared local date. Positive afternoon-minus-morning values indicate higher concentrations in the afternoon. Differences use unrounded daily means.

## Comparing locations on the same dates

Between-location differences use Humboldt Park minus Portage Park for the same session on each shared date.

| Window | Days | Mean difference | Median difference | Humboldt Park lower | Tied |
| --- | ---: | ---: | ---: | ---: | ---: |
| Morning | 494 | +0.36 | -0.05 | 256 | 8 |
| Afternoon | 494 | +0.29 | -0.07 | 256 | 8 |

## Seasonal and day-type differences

![Seasonal PM2.5 distributions](../output/scheduling/seasonal_pm25.png)

| Group | Venue | Days | Morning mean | Afternoon mean | Paired difference |
| --- | --- | ---: | ---: | ---: | ---: |
| Winter | Portage Park | 158 | 9.44 | 8.91 | -0.53 |
| Winter | Humboldt Park | 158 | 9.21 | 8.63 | -0.58 |
| Spring | Portage Park | 153 | 7.85 | 6.80 | -1.05 |
| Spring | Humboldt Park | 153 | 7.95 | 6.86 | -1.09 |
| Summer | Portage Park | 92 | 15.76 | 13.98 | -1.77 |
| Summer | Humboldt Park | 92 | 15.77 | 13.98 | -1.78 |
| Fall | Portage Park | 91 | 9.11 | 7.91 | -1.20 |
| Fall | Humboldt Park | 91 | 11.31 | 9.86 | -1.45 |
| Weekday | Portage Park | 354 | 10.65 | 9.42 | -1.23 |
| Weekday | Humboldt Park | 354 | 11.00 | 9.73 | -1.28 |
| Weekend | Portage Park | 140 | 8.59 | 8.01 | -0.58 |
| Weekend | Humboldt Park | 140 | 8.97 | 8.23 | -0.74 |

Meteorological seasons pool calendar dates by month. Weekdays are Monday through Friday, and weekends are Saturday and Sunday. The figure uses distributions of daily session means. The CSV contains quantiles and counts for each venue, season, day type and window.

## Coverage and sensitivity

Independent early/late window coverage supports 494 common-date candidates. Exact hourly overlap excludes 0 of those dates. Both windows have all three common hours on 492 dates.

| Venue | Independently eligible dates | Morning matched hours | Afternoon matched hours | Complete-window PM − AM |
| --- | ---: | ---: | ---: | ---: |
| Portage Park | 554 | 1480 | 1482 | -1.05 |
| Humboldt Park | 514 | 1480 | 1482 | -1.12 |

Both assignments are in the S18 primary distance band. The historical facts come from the same EPA 88101 monitor keys and rounded coordinates selected in S18. The distances describe proximity to each park point. The observations describe conditions at the two monitors during this coverage period. Hourly readings from nearby days can be correlated.

## Consecutive hours above 35 µg/m³

Episodes use all available UTC hours on the same retained local dates, including hours outside the two sessions. A missing, excluded or non-elevated hour breaks a run. An episode touching missing data has a reported duration limited to the observed part.

| Venue | Observed / possible hours | Episodes | Elevated hours | Longest episode (hours) | Episodes next to missing data |
| --- | ---: | ---: | ---: | ---: | ---: |
| Portage Park | 11,814 / 11,855 | 31 | 197 | 36 | 2 |
| Humboldt Park | 11,808 / 11,855 | 47 | 222 | 36 | 4 |

Independent Snowflake SQL reproduced starts, ends, durations and peaks for all 78 episodes. [Episode verification](../output/scheduling/episode_verification.json).

## Reproduction

The frozen Snowflake query `01c8e063-010a-5382-0013-ceb20003737a` returned the hourly facts, the SQL matched windows, and the archive commit ledger at 2026-12-05 22:59:14.022 UTC. Python independently verified all 1,976 venue/date/window counts and means against those SQL results. The snapshot retains both the S18 mapping hash and the warehouse commit identities.

Use Python 3.15 with the project analysis extra to replay the snapshot offline.

```sh
.venv/bin/python -m analysis.scheduling \
  --snapshot output/scheduling/snapshot.json.gz \
  --report docs/analysis_findings_portage_humboldt.md
```

[Source snapshot](../output/scheduling/snapshot.json.gz) · [Daily window pairs](../output/scheduling/daily.csv) · [Distributions](../output/scheduling/distributions.csv) · [Paired differences](../output/scheduling/contrasts.csv) · [Complete-window results](../output/scheduling/complete_contrasts.csv) · [Episodes](../output/scheduling/episodes.csv) · [Notebook](../analysis/scheduling.ipynb).
