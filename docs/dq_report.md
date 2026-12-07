# Data quality after Silver processing

Checked at 2026-12-06T02:20:01.323081+00:00. Regenerate with `.venv/bin/python -m analysis.silver_quality`.

Counts describe the loaded scope. Raw backlog, source availability and hourly acceptance are different quantities. [Baseline source findings](eda_findings.md) retain the earlier snapshot.

## Canonical PurpleAir reports

| Cohort | Distinct reports | Usable reports | Sensors | Latest UTC report |
| --- | ---: | ---: | ---: | --- |
| campaign_3min | 10,911 | 10,837 | 20 | 2026-12-06 01:49:33 |
| prior_trial | 9,712 | 7,582 | 134 | 2026-12-04 20:59:45 |

Reasons can overlap. The denominator is distinct reports in that cohort, not retrieved rows. A usable trial report is not an accepted campaign hour.

| Cohort | Rejection reason | Reports | Share |
| --- | --- | ---: | ---: |
| campaign_3min | project_ab_disagreement | 21 | 0.19% |
| campaign_3min | stale_or_invalid_clock | 53 | 0.49% |
| prior_trial | missing_channel | 74 | 0.76% |
| prior_trial | missing_humidity | 708 | 7.29% |
| prior_trial | project_ab_disagreement | 1,508 | 15.53% |
| prior_trial | stale_or_invalid_clock | 170 | 1.75% |

## Campaign hourly coverage

| UTC hour | Sensors | Unique reports | Valid reports | Valid response bins, min–max | Accepted sensors |
| --- | ---: | ---: | ---: | --- | ---: |
| 2026-12-04 21:00:00 | 20 | 368 | 365 | 18–19 | 20 |
| 2026-12-04 22:00:00 | 20 | 360 | 353 | 10–20 | 16 |
| 2026-12-04 23:00:00 | 20 | 391 | 387 | 17–21 | 20 |
| 2026-12-05 00:00:00 | 20 | 378 | 376 | 16–20 | 19 |
| 2026-12-05 01:00:00 | 20 | 389 | 389 | 18–20 | 20 |
| 2026-12-05 02:00:00 | 20 | 375 | 371 | 15–20 | 19 |
| 2026-12-05 03:00:00 | 20 | 373 | 373 | 16–20 | 19 |
| 2026-12-05 04:00:00 | 20 | 380 | 378 | 9–20 | 19 |
| 2026-12-05 05:00:00 | 20 | 394 | 394 | 14–20 | 19 |
| 2026-12-05 06:00:00 | 20 | 383 | 379 | 12–20 | 19 |
| 2026-12-05 07:00:00 | 20 | 362 | 358 | 15–20 | 17 |
| 2026-12-05 08:00:00 | 20 | 387 | 381 | 17–20 | 20 |
| 2026-12-05 09:00:00 | 20 | 371 | 368 | 15–20 | 14 |
| 2026-12-05 10:00:00 | 20 | 393 | 392 | 18–20 | 20 |
| 2026-12-05 11:00:00 | 20 | 371 | 369 | 17–20 | 20 |
| 2026-12-05 12:00:00 | 20 | 376 | 375 | 14–20 | 18 |
| 2026-12-05 13:00:00 | 20 | 380 | 379 | 16–20 | 19 |
| 2026-12-05 14:00:00 | 20 | 382 | 382 | 17–21 | 20 |
| 2026-12-05 15:00:00 | 20 | 381 | 380 | 16–20 | 19 |
| 2026-12-05 16:00:00 | 20 | 376 | 373 | 15–21 | 17 |
| 2026-12-05 17:00:00 | 20 | 362 | 358 | 10–20 | 17 |
| 2026-12-05 18:00:00 | 20 | 371 | 370 | 14–21 | 19 |
| 2026-12-05 19:00:00 | 20 | 372 | 367 | 14–19 | 19 |
| 2026-12-05 20:00:00 | 20 | 383 | 380 | 17–20 | 20 |
| 2026-12-05 21:00:00 | 20 | 379 | 378 | 14–20 | 19 |
| 2026-12-05 22:00:00 | 20 | 389 | 386 | 18–20 | 20 |
| 2026-12-05 23:00:00 | 20 | 399 | 396 | 17–21 | 20 |
| 2026-12-06 00:00:00 | 20 | 392 | 392 | 15–21 | 19 |
| 2026-12-06 01:00:00 | 20 | 294 | 288 | 3–17 | 2 |
| 2026-12-06 02:00:00 | 20 | 0 | 0 | 0–0 | 0 |

## Latest AirNow snapshot per UTC hour

| Pollutant | Status | Station-hours | Usable concentrations | Usable AQI |
| --- | --- | ---: | ---: | ---: |
| CO | blank_slot | 24,738 | 0 | 0 |
| NO2 | blank_slot | 24,090 | 0 | 0 |
| NO2 | present | 648 | 640 | 648 |
| OZONE | aqi_only | 44 | 0 | 44 |
| OZONE | blank_slot | 21,627 | 0 | 0 |
| OZONE | present | 3,067 | 3,067 | 3,067 |
| PM10 | aqi_only | 53 | 0 | 53 |
| PM10 | blank_slot | 22,398 | 0 | 0 |
| PM10 | present | 2,287 | 2,285 | 2,286 |
| PM25 | aqi_only | 48 | 0 | 48 |
| PM25 | blank_slot | 11,398 | 0 | 0 |
| PM25 | present | 13,276 | 13,176 | 13,261 |
| PM25 | withdrawn_value | 16 | 0 | 0 |
| SO2 | blank_slot | 22,802 | 0 | 0 |
| SO2 | present | 1,936 | 1,936 | 0 |

Full coverage, excluded-snapshot counts, commit identities and query IDs: [JSON evidence](../output/quality/silver.json). [Methods and limitations](purpleair_methods.md).
