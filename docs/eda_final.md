# Final exploratory data analysis

Live observations before **Dec 05, 2026 19:28 CST**. Silver extraction **Dec 05, 2026 19:30 CST**. The live campaign was still open at this observation cutoff.

## EPA AirData archive

The nationwide hourly archive has **907,024,502 records** across 1990–2026. The staged CSV inputs total **218.7 GB**. Counts reconcile to the frozen load by archive year and EPA parameter. The published 2026 catalog covers part of the year.

![National archive volume and per-pollutant concentration histograms](../output/eda/dec05/epa_archive.png)

Statistics use the standardized unit for each pollutant. Histogram bins partition all nonmissing records, including zeros and negative readings. Percentiles are approximate. A qualifier or high tail identifies rows to inspect. Regulatory exceedances require pollutant-specific averaging and methods.

| Parameter | Unit | Rows | Sites | Monitor series | Missing | Negative | Qualified | P05 | Median | P95 | P99 | Range |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CO (42101) | ppb | 111,915,207 | 1,213 | 1,250 | 0 | 231,615 | 1,520,352 | 0.000 | 400.000 | 1,996.098 | 3,699.481 | -500.000 to 65,900.000 |
| SO₂ (42401) | ppb | 158,631,901 | 1,695 | 1,764 | 0 | 2,606,412 | 3,326,424 | 0.000 | 1.000 | 14.000 | 36.301 | -4.000 to 7,131.000 |
| NO₂ (42602) | ppb | 118,702,199 | 1,253 | 1,341 | 0 | 473,368 | 2,641,173 | 0.400 | 7.554 | 36.010 | 51.974 | -5.000 to 693.100 |
| Ozone (44201) | ppb | 296,543,739 | 2,602 | 2,762 | 0 | 39,582 | 9,083,843 | 2.000 | 30.000 | 60.000 | 76.000 | -8.000 to 500.000 |
| PM10 (81102) | µg/m³ | 68,408,453 | 896 | 1,036 | 0 | 450,571 | 2,838,789 | 3.000 | 17.000 | 62.150 | 126.346 | -1,352.000 to 61,498.000 |
| PM2.5 FRM/FEM (88101) | µg/m³ | 87,419,505 | 1,206 | 1,911 | 0 | 2,263,272 | 5,885,222 | 0.700 | 6.100 | 20.000 | 35.189 | -73.400 to 1,467.200 |
| PM2.5 non-FRM/FEM (88502) | µg/m³ | 65,403,498 | 898 | 986 | 0 | 896,302 | 1,463,680 | 1.000 | 7.000 | 23.000 | 39.882 | -1,647.700 to 1,525.600 |

[Annual counts, units, percentile estimates and flag counts](../output/eda/dec05/epa_profile.csv)


## Chicago-area PM2.5 coverage

Chicago-area records use the project study boundary. Coverage is grouped by Chicago calendar year and EPA monitor key. A gap is an unobserved aligned UTC hour between that series' first and last aligned sample in the year. Sampling schedules, start and end dates, and missing records all affect the gap measure. Eligible concentrations are hour-aligned, nonnegative, in µg/m³ and outside the superseded-method category.

| Parameter | Years with eligible hours | Eligible monitor series | Eligible monitor-hours | Unobserved hours in spans |
| --- | --- | --- | --- | --- |
| PM2.5 FRM/FEM (88101) | 2008–2026 | 35 | 951,025 | 57,795 |
| PM2.5 non-FRM/FEM (88502) | 2003–2025 | 11 | 958,075 | 70,761 |

![Eligible Chicago monitor series and within-span coverage by year](../output/eda/dec05/chicago_coverage.png)

The five-park scheduling result uses the stricter S19 common-date filter. It has 411 dates across four distinct monitor series. Garfield and Douglass share Liberty School. [Scheduling comparison](analysis_findings.md)

[Monitor-year and seasonal detail](../output/eda/dec05/chicago_monitor_coverage.csv)


## PurpleAir and AirNow

The Silver profile uses committed records observed before the stated cutoff. This is the loaded scope. GCS may hold additional retrievals awaiting publication. The configured PurpleAir campaign runs from Dec 04, 2026 15:00 CST to Dec 10, 2026 00:00 CST on a three-minute request schedule. Native report intervals are measured between distinct device timestamps. Age is the device timestamp-to-response delay.

### PurpleAir

| Cohort | Reporting sensors | Usable sensors | Distinct reports | Usable | Replayed deliveries | Missing RH | Missing channel | Age >180 s | Median interval (s) | P95 age (s) | P95 A/B gap | RH P05–P95 (%) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| campaign_3min | 20 | 20 | 10,555 | 99.4% | 565 | 0 | 0 | 48 | 239.0 | 135.0 | 3.00 | 49.0–100.0 |
| prior_trial | 134 | 121 | 9,712 | 78.1% | 29 | 708 | 74 | 170 | 3,600.0 | 140.0 | 4,922.82 | 30.0–76.0 |

The campaign has **520 QC-passing sensor-hours** out of 560 closed sensor-hour slots in Silver. A/B gaps use raw CF1 channel concentrations in µg/m³. Row-level flag counts can overlap.

[QC reason counts](../output/eda/dec05/purpleair_flags.csv) · [Closed sensor-hour detail](../output/eda/dec05/purpleair_hours.csv)

### AirNow

| Pollutant | Station-hours | Usable concentration | Blank | AQI only | Withdrawn | Negative raw | Changed / repeated |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CO | 24,092 | 0.0% | 24,092 | 0 | 0 | 0 | 0 / 21,508 |
| NO2 | 24,092 | 2.6% | 23,461 | 0 | 0 | 8 | 32 / 21,508 |
| OZONE | 24,092 | 12.4% | 21,065 | 44 | 0 | 0 | 182 / 21,508 |
| PM10 | 24,092 | 9.3% | 21,803 | 53 | 0 | 2 | 318 / 21,508 |
| PM25 | 24,092 | 53.4% | 11,061 | 48 | 16 | 99 | 567 / 21,508 |
| SO2 | 24,092 | 7.8% | 22,204 | 0 | 0 | 0 | 104 / 21,508 |

The latest complete retrieval defines each station-hour slot. Changed on repeat is the number of station-hour keys with different observed payloads divided by the count seen in multiple snapshots in the Silver history. Preliminary AQI remains a separate measure.

Concentration percentile estimates use usable measurements in each unit.

| Pollutant | Unit | P05 | Median | P95 |
| --- | --- | --- | --- | --- |
| NO2 | ppb | 0.61 | 7.80 | 25.49 |
| OZONE | ppb | 0.00 | 21.00 | 38.00 |
| PM10 | ug/m3 | 3.00 | 14.00 | 37.00 |
| PM25 | ug/m3 | 1.80 | 7.00 | 21.27 |
| SO2 | ppb | 0.10 | 0.90 | 2.30 |

![PurpleAir hourly sensor coverage and AirNow availability](../output/eda/dec05/live_quality.png)

[Campaign PM2.5 coverage by AirNow station](../output/eda/dec05/airnow_pm25_stations.csv) · [AirNow profile by pollutant and unit](../output/eda/dec05/airnow_profile.csv)


## Cross-source coverage and validation

![Frozen S18 park-to-monitor assignments](../output/eda/dec05/venue_assignments.png)

The closest assigned observations represent nearby monitoring points. Multiple park assignments can share one monitor. The mapping file retains assignment distances and gaps. [Venue mapping methods](venue_mapping.md)

The approved EPA CF1 correction was checked on paired UTC hours against nearby AirNow PM2.5. Each reference station-hour gets equal weight after averaging its paired sensors. The primary and exploratory distance strata remain separate. This validation snapshot was read at **Dec 05, 2026 19:28 CST**. It is a nearby-site comparison with preliminary AirNow values. EPA AirData's latest archive period precedes the live campaign.

All errors below are in µg/m³.

| Distance stratum | Reference-hours | Stations | Raw MAE | Corrected MAE | Raw signed bias | Corrected signed bias |
| --- | --- | --- | --- | --- | --- | --- |
| primary | 259 | 11 | 7.67 | 1.41 | 7.65 | 0.60 |
| exploratory | 59 | 3 | 7.04 | 1.36 | 7.04 | 0.96 |

![Raw versus corrected PurpleAir compared with nearby AirNow in the holdout](../output/eda/dec05/calibration/holdout_scatter.png)

[Validation metrics](../output/eda/dec05/calibration/metrics.json) · [Calibration methods and humidity-stratified errors](../output/eda/dec05/calibration/report.md)


## Findings that changed the design

1. **National archive depth and local PM2.5 support differ.** The volume chart covers 37 archive years, while the Chicago PM2.5 monitor chart starts later and varies by method. We use a fixed Chicago venue cohort with overlapping hours for scheduling decisions.
2. **Polling cadence and device report cadence differ.** The median distinct device interval was 239.0 seconds in the campaign and 3,600.0 seconds in the trial. We retain separate cohorts, deduplicate by device timestamp, and require distinct responses with sufficient hourly coverage.
3. **AirNow station-hour slots can be blank, AQI-only or revised.** We keep explicit status fields and use the latest complete snapshot so an earlier concentration cannot silently fill a withdrawal.
4. **Some parks share a monitor and coverage varies by distance.** We show assignments and gaps alongside comparisons, combine shared monitor series for episode counts, and report nearby primary and exploratory validation separately.


## Reproduce and refresh

The aggregate [EDA snapshot](../output/eda/dec05/snapshot.json.gz) and its checksum preserve the inputs used to draw each new chart. The [EDA notebook](../analysis/eda/final_eda.ipynb) can regenerate the report without warehouse access.

| Snowflake dataset | Query ID | SQL SHA-256 |
| --- | --- | --- |
| chicago | 01c8e0fa-020a-375c-0013-ceb200034d6a | 052a59f25d5f6fd970f668f3cf9f3b35b7431692366cc2cf0c0a8c08f6f30a0b |
| epa | 01c8e0f8-020a-533d-0013-ceb20003a16a | 673933192c32c27eb4529ae9ef47ea0461ccdc0a40f595ce7225cffd46e7e510 |
| live | 01c8e0fa-020a-533d-0013-ceb20003a16e | 3bde04462bbaa71874c36f0c702d00144275815baa0768a4b5c921814426a5e5 |

```sh
.venv/bin/python -m analysis.eda.study --snapshot output/eda/dec05/snapshot.json.gz
```

To refresh the live sections after the campaign, allow the final GCS snapshots to load through Silver. Run S17 again with a new calibration snapshot, then run this study with --extract, --refresh-from pointing to this EDA snapshot, a new --snapshot path, --calibration-metrics pointing to the new S17 metrics, and --cutoff-utc 2026-12-10T06:00:00+00:00. The historical profile can be reused while the reconciled archive remains the same.

