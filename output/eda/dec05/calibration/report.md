# S17 — PurpleAir–AirNow matching and correction evaluation

Frozen Silver statement: **2026-12-06 01:28:10.770 UTC**. This is an interim nearby-station agreement check during the active campaign.

Primary holdout MAE: **7.668 → 1.409 µg/m³**; signed bias: **7.655 → 0.600 µg/m³**. The denominator is 259 reference-hours at 11 stations, covering 24 distinct UTC hours over 1 UTC dates (2026-12-05T00:00:00+00:00 through 2026-12-05T23:00:00+00:00). There are 393 underlying sensor-hour pairs. A lower pooled error does not establish improvement at every sensor.

## Reproduce and update

Install the project analysis extra with Python 3.15 if needed: `.venv/bin/python -m pip install -e '.[analysis,warehouse,dev]'`.

Reproduce this frozen result without Snowflake or an API call:

```sh
.venv/bin/python -m analysis.calibration --snapshot output/eda/dec05/calibration/snapshot.json.gz --report output/eda/dec05/calibration/report.md
```

For a later snapshot, use a new directory (existing snapshots cannot be replaced):

```sh
.venv/bin/python -m analysis.calibration --extract \
  --snapshot output/calibration/next_review/snapshot.json.gz \
  --report output/calibration/next_review/report.md
```

Keep the same frozen cohort, baseline and split to compare snapshots. AirNow revisions and later Silver loads can change old hours; never splice different snapshot results together or tune the EPA formula using this holdout.

## Spatial assignment

20/20 sensors are spatially matched to 14 reference stations. Eligibility is fixed using the pre-campaign review (2026-11-09T07:00:00+00:00 through 2026-11-12T06:00:00+00:00): at least 65/72 valid PM2.5 hours and membership in the study counties. Every sensor selects the nearest eligible station by Haversine distance (Earth radius 6371.0088 km); exact ties use source site ID. Nine- and twelve-digit AirNow IDs remain unchanged. No AQS monitor-method crosswalk or FRM/FEM qualification is inferred from a station ID.

Primary: ≤5 km. Exploratory: >5–10 km, reported separately. More distant sensors remain unmatched. Assignments use the reviewed pre-campaign sensor coordinates, never holdout concentrations or the number of available holdout hours. Every contributing PA report and the same-hour AirNow metadata must be within 0.2 km of their baseline locations; all same-hour distances must also stay inside their fixed distance stratum. Moved/missing coordinates are excluded for review, not silently remapped.

Nearest-site matching naturally favors spatial proximity, but **no physical collocations have been verified**. Public coordinates do not establish inlet height, airflow or site conditions. EPA's testing guidance describes much closer placement (within 20 m horizontally), and at least 30 consecutive days of base field testing. This short, kilometer-separated campaign does not meet that design. [EPA sensor testing FAQ](https://www.epa.gov/air-sensor-toolbox/frequently-asked-questions-reports-air-sensor-performance-testing-protocols).

## Temporal pairing, quality and split

AirNow HourlyAQObs timestamps denote the beginning of the UTC measurement hour. Join exactly to the PA report-time hour [h,h+1); no time-zone offset, lag search, interpolation or nearest-hour substitution is used. The reference is the raw hourly PM25 concentration, **not the NowCast AQI**. AirNow values are preliminary and revisionable. [Official file specification](https://docs.airnowapi.org/docs/HourlyAQObsFactSheet.pdf).

Use closed, eligible campaign PA_HOURLY rows: ≥17 unique valid reports, ≥17 distinct 3-minute response bins, ≥35 minutes span, both CF1 channels and humidity, outdoor/fresh observations and the existing A/B screens. These are sampled hourly estimates, not continuous hourly means. Compare `pm25_cf1_mean` to `pm25_corrected` on exactly the same hours and accepted reports; `raw_mean_all_reports` would confound filtering with correction. Negative corrected results are retained, not clipped. [Silver QC and fixed EPA correction](../../../../docs/purpleair_methods.md).

Only present, concentration-usable AirNow PM25 observations in µg/m³ are accepted. Blank, AQI-only, withdrawn, negative/unusable concentrations or missing hours are excluded with explicit reasons. Keep the assigned reference when it has no observation; do not use an older revision or a farther station as a substitute.

Train: [2026-12-04T21:00:00Z, 2026-12-05T00:00:00Z); holdout: [2026-12-05T00:00:00Z, 2026-12-10T06:00:00Z). The split is fixed at UTC midnight and applied identically to every sensor and reference. The train window contains 3 scheduled hours; **no local adjustment is fitted**. The published EPA formula was fixed in S16. This split supports a descriptive holdout evaluation of that formula, not evidence for a locally trained model. No random row split, hyperparameter search or holdout-driven sensor/threshold selection is performed.

## Paired error metrics

Bias = mean(sensor − reference); positive values indicate over-reading. MAE = mean(|sensor − reference|); RMSE = sqrt(mean((sensor − reference)²)). All values below are µg/m³. Positive MAE reduction means improvement.

The primary regional summary averages accepted co-paired sensors within each reference × UTC hour × distance stratum **before** calculating errors. Each reference-hour then has equal weight. Sensor-hours are also shown as diagnostics; sensors sharing a station/hour are not independent reference-site replicates. Reference-hours remain serially correlated, and station availability can vary. No confidence interval or significance claim is made from this short record.

| Split | Distance | Grain | N | Sites | Hours | Raw bias | EPA bias | Raw MAE | EPA MAE | MAE reduction | Raw RMSE | EPA RMSE |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| train | primary | sensor_hour | 44 | 11 | 3 | 7.366 | 0.261 | 7.465 | 1.521 | 5.944 | 8.012 | 1.980 |
| train | exploratory | sensor_hour | 8 | 3 | 3 | 7.260 | 1.109 | 7.260 | 1.109 | 6.151 | 7.527 | 1.281 |
| holdout | primary | sensor_hour | 393 | 11 | 24 | 8.024 | 0.849 | 8.033 | 1.832 | 6.201 | 9.146 | 2.453 |
| holdout | exploratory | sensor_hour | 59 | 3 | 24 | 7.042 | 0.962 | 7.042 | 1.356 | 5.686 | 7.931 | 1.860 |
| train | primary | reference_hour | 30 | 11 | 3 | 6.898 | 0.053 | 7.043 | 1.242 | 5.801 | 7.534 | 1.705 |
| train | exploratory | reference_hour | 8 | 3 | 3 | 7.260 | 1.109 | 7.260 | 1.109 | 6.151 | 7.527 | 1.281 |
| holdout | primary | reference_hour | 259 | 11 | 24 | 7.655 | 0.600 | 7.668 | 1.409 | 6.258 | 8.523 | 1.915 |
| holdout | exploratory | reference_hour | 59 | 3 | 24 | 7.042 | 0.962 | 7.042 | 1.356 | 5.686 | 7.931 | 1.860 |

![Holdout paired concentrations](holdout_scatter.png)

## Sensor-level holdout and matching distances

| Sensor | Reference | Distance km | Stratum | Paired hours | Raw bias | EPA bias | Raw MAE | EPA MAE |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 87741 | 170310057 CHI_SP | 3.711 | primary | 24 | 4.284 | -3.076 | 4.284 | 3.076 |
| 101643 | 840170310052 CHI_MAYFAIR | 3.175 | primary | 24 | 9.711 | -0.044 | 9.711 | 0.673 |
| 164317 | 170434002 Naperville | 0.724 | primary | 20 | 3.358 | 0.061 | 3.358 | 0.499 |
| 175417 | 170313103 SCHILPRK | 1.007 | primary | 22 | 6.205 | -1.464 | 6.205 | 1.539 |
| 175455 | 170310022 CHI_WASH | 3.593 | primary | 23 | 6.337 | -0.435 | 6.337 | 1.058 |
| 185079 | 840180890034 East Chicago - Marina | 2.630 | primary | 24 | 6.645 | -0.029 | 6.645 | 0.374 |
| 192837 | 170310057 CHI_SP | 2.262 | primary | 24 | 9.659 | 4.003 | 9.659 | 4.003 |
| 195219 | 170316005 Cicero Liberty | 3.418 | primary | 22 | 11.081 | 2.919 | 11.081 | 2.919 |
| 244039 | 170310076 CHI_COM | 5.595 | exploratory | 12 | 11.316 | 2.242 | 11.316 | 2.410 |
| 247067 | 170314007 DESPLNS | 3.857 | primary | 24 | 5.715 | 0.837 | 5.715 | 1.210 |
| 254189 | 840170311016 McCook | 3.713 | primary | 24 | 5.999 | -0.764 | 5.999 | 1.066 |
| 271809 | 840170310052 CHI_MAYFAIR | 3.309 | primary | 24 | 13.259 | 0.680 | 13.259 | 1.106 |
| 280642 | 170316005 Cicero Liberty | 4.954 | primary | 21 | 16.310 | 4.907 | 16.310 | 4.907 |
| 287190 | 171971002 Joliet | 1.368 | primary | 24 | 10.177 | 2.746 | 10.177 | 2.746 |
| 288452 | 171971002 Joliet | 1.645 | primary | 23 | 5.619 | 0.749 | 5.619 | 0.852 |
| 304088 | 170314201 NORTHBRK | 5.152 | exploratory | 24 | 6.331 | 0.007 | 6.331 | 0.683 |
| 310731 | 170314007 DESPLNS | 3.417 | primary | 24 | 8.534 | 1.957 | 8.534 | 2.327 |
| 312091 | 840170890007 Aurora | 4.571 | primary | 23 | 6.505 | 1.007 | 6.651 | 1.652 |
| 314513 | 170434002 Naperville | 2.217 | primary | 23 | 7.105 | 0.680 | 7.105 | 1.256 |
| 325302 | 170310001 ALSIP | 7.888 | exploratory | 23 | 5.554 | 1.291 | 5.554 | 1.507 |

MAE decreased for 20/20 sensors with holdout pairs. This count includes the separately labeled exploratory sensors.

![Sensor-level MAE](sensor_mae.png)

## Exclusions and coverage

Mutually exclusive first-failure reasons across the frozen PA campaign hour grid (including its current open hour):

| Outcome | Sensor-hours |
| --- | ---: |
| airnow_blank_slot | 2 |
| airnow_missing_hour | 12 |
| airnow_withdrawn_value | 2 |
| pa_ineligible | 40 |
| pa_open_hour | 20 |
| paired | 504 |

train: 3/3 distinct loaded grid hours have at least one pair. These are observed snapshot counts, not a completeness claim for the planned end of the campaign.

holdout: 24/26 distinct loaded grid hours have at least one pair. These are observed snapshot counts, not a completeness claim for the planned end of the campaign.

## Evidence and limitations

- Frozen input: [snapshot](snapshot.json.gz), SHA-256 `25de63ae0318dea8260bfd2edbaf6c8595103913e9ffe8ef0228e03faee3b4c7`.
- Snowflake SELECT query: `01c8e0f8-020a-533d-0013-ceb20003a162`. All source tables and the processed-batch ledger are exported by one UNION ALL statement, so a concurrent atomic Silver refresh cannot mix versions across separate extraction queries. [Snowflake statement isolation](https://docs.snowflake.com/en/sql-reference/transactions#read-committed-isolation-level).
- [Metrics and provenance](metrics.json), [paired observations](pairs.csv), [reference-hour aggregates](reference_hours.csv), [every grid hour and exclusion](audit.csv), [spatial assignments](matches.csv).
- Each pair retains PA/AirNow row hashes, Silver method versions and AirNow source record/snapshot identities. PA contributor IDs, coordinates, source SQL and immutable Bronze commit identities are retained in the compressed snapshot. Baseline file hashes freeze the pre-campaign selection evidence.
- EPA history currently ends before this December campaign and provides no simultaneous AQS comparator. AirNow is a nearby preliminary reference, not independent certified ground truth.
- Spatial gradients, unverified siting, winter-only short coverage and the sampled PA hourly mean can contribute to differences. These metrics describe this frozen cohort and period, not all of Chicago or performance across seasons and high-pollution events.
- S17 implementation and reproducibility are complete; empirical validation remains provisional until a longer campaign record is available. Re-run on later data with the same choices; retain both improving and worsening sensor results.
