# Final exploratory data analysis

Live observations before **Dec 07, 2026 15:53 CST**. Silver extraction **Dec 07, 2026 15:53 CST**. The live campaign was still open at this observation cutoff.

## EPA AirData archive

The nationwide hourly archive has **907,024,502 records** across 1990–2026. The staged CSV inputs total **218.7 GB**. Counts reconcile to the frozen load by archive year and EPA parameter. The published 2026 catalog covers part of the year.

![National archive volume and per-pollutant concentration histograms](../output/eda/dec07/epa_archive.png)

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

**Reading the Missing column.** It counts null concentrations and is 0 for every pollutant because EPA does not publish a row for an hour that was not measured: a missing observation is a missing row, not an empty cell. Real gaps are therefore measured in the Chicago coverage section below as *Unobserved hours in spans*.

**Extreme values.** The maxima (for example CO 65,900 ppb, PM10 61,498 µg/m³) and the negative minima (down to −1,647.7 µg/m³ for PM2.5 non-FRM/FEM) are kept and flagged, not deleted. We did not trace individual records to a cause; a high tail or a qualifier only marks rows worth inspecting. The Chicago scheduling study reads only PM2.5 (88101) at four monitor series on its retained dates. The highest hourly reading there falls at 22:00 local, outside both class windows ([hour-of-day profile](analysis_findings.md#pm25-through-the-day)), and the episode and window statistics use the same data, so the national extremes above do not enter them.

[Annual counts, units, percentile estimates and flag counts](../output/eda/dec07/epa_profile.csv)


## Chicago-area PM2.5 coverage

Chicago-area records use the project study boundary. Coverage is grouped by Chicago calendar year and EPA monitor key. A gap is an unobserved aligned UTC hour between that series' first and last aligned sample in the year. Sampling schedules, start and end dates, and missing records all affect the gap measure. Eligible concentrations are hour-aligned, nonnegative, in µg/m³ and outside the superseded-method category.

| Parameter | Years with eligible hours | Eligible monitor series | Eligible monitor-hours | Unobserved hours in spans |
| --- | --- | --- | --- | --- |
| PM2.5 FRM/FEM (88101) | 2008–2026 | 35 | 951,025 | 57,795 |
| PM2.5 non-FRM/FEM (88502) | 2003–2025 | 11 | 958,075 | 70,761 |

![Eligible Chicago monitor series and within-span coverage by year](../output/eda/dec07/chicago_coverage.png)

The five-park scheduling result uses the stricter S19 common-date filter. It has 411 dates across four distinct monitor series. Garfield and Douglass share Liberty School. [Scheduling comparison](analysis_findings.md)

[Monitor-year and seasonal detail](../output/eda/dec07/chicago_monitor_coverage.csv)


## PurpleAir and AirNow

The Silver profile uses committed records observed before the stated cutoff. This is the loaded scope. GCS may hold additional retrievals awaiting publication. The configured PurpleAir campaign runs from Dec 04, 2026 15:00 CST to Dec 10, 2026 00:00 CST on a three-minute request schedule. Native report intervals are measured between distinct device timestamps. Age is the device timestamp-to-response delay.

### PurpleAir

| Cohort | Reporting sensors | Usable sensors | Distinct reports | Usable | Replayed deliveries | Missing RH | Missing channel | Age >180 s | Median interval (s) | P95 age (s) | P95 A/B gap | RH P05–P95 (%) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| campaign_3min | 20 | 20 | 26,903 | 99.1% | 1,817 | 0 | 0 | 147 | 239.0 | 139.0 | 3.00 | 41.0–100.0 |
| prior_trial | 134 | 121 | 9,712 | 78.1% | 29 | 708 | 74 | 170 | 3,600.0 | 140.0 | 4,922.13 | 30.0–76.0 |

The campaign has **1,324 QC-passing sensor-hours** out of 1,440 closed sensor-hour slots in Silver. A/B gaps use raw CF1 channel concentrations in µg/m³. Row-level flag counts can overlap.

[QC reason counts](../output/eda/dec07/purpleair_flags.csv) · [Closed sensor-hour detail](../output/eda/dec07/purpleair_hours.csv)

### AirNow

| Pollutant | Station-hours | Usable concentration | Blank | AQI only | Withdrawn | Negative raw | Changed / repeated |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CO | 28,766 | 0.0% | 28,766 | 0 | 0 | 0 | 0 / 26,258 |
| NO2 | 28,766 | 2.6% | 28,014 | 0 | 0 | 8 | 50 / 26,258 |
| OZONE | 28,766 | 12.2% | 25,192 | 53 | 0 | 0 | 275 / 26,258 |
| PM10 | 28,766 | 9.2% | 26,044 | 62 | 0 | 2 | 452 / 26,258 |
| PM25 | 28,766 | 52.9% | 13,361 | 55 | 17 | 116 | 850 / 26,258 |
| SO2 | 28,766 | 7.8% | 26,519 | 0 | 0 | 0 | 160 / 26,258 |

The latest complete retrieval defines each station-hour slot. Changed on repeat is the number of station-hour keys with different observed payloads divided by the count seen in multiple snapshots in the Silver history. Preliminary AQI remains a separate measure.

Concentration percentile estimates use usable measurements in each unit.

| Pollutant | Unit | P05 | Median | P95 |
| --- | --- | --- | --- | --- |
| NO2 | ppb | 0.70 | 7.65 | 25.20 |
| OZONE | ppb | 0.00 | 20.00 | 36.00 |
| PM10 | ug/m3 | 3.00 | 13.00 | 35.00 |
| PM25 | ug/m3 | 1.70 | 6.90 | 20.49 |
| SO2 | ppb | 0.10 | 0.90 | 2.20 |

![PurpleAir hourly sensor coverage and AirNow availability](../output/eda/dec07/live_quality.png)

[Campaign PM2.5 coverage by AirNow station](../output/eda/dec07/airnow_pm25_stations.csv) · [AirNow profile by pollutant and unit](../output/eda/dec07/airnow_profile.csv)


## Cross-source coverage and validation

![Frozen S18 park-to-monitor assignments](../output/eda/dec07/venue_assignments.png)

The closest assigned observations represent nearby monitoring points. Multiple park assignments can share one monitor. The mapping file retains assignment distances and gaps. [Venue mapping methods](venue_mapping.md)

The approved EPA CF1 correction was checked on paired UTC hours against nearby AirNow PM2.5. Each reference station-hour gets equal weight after averaging its paired sensors. The primary and exploratory distance strata remain separate. This validation snapshot was read at **Dec 07, 2026 15:53 CST**. It is a nearby-site comparison with preliminary AirNow values. EPA AirData's latest archive period precedes the live campaign.

All errors below are in µg/m³.

| Distance stratum | Reference-hours | Stations | Raw MAE | Corrected MAE | Raw signed bias | Corrected signed bias |
| --- | --- | --- | --- | --- | --- | --- |
| primary | 733 | 11 | 5.51 | 1.54 | 5.17 | 0.10 |
| exploratory | 176 | 3 | 5.08 | 1.24 | 4.87 | 0.55 |

![Raw versus corrected PurpleAir compared with nearby AirNow in the holdout](../output/eda/dec07/calibration/holdout_scatter.png)

[Validation metrics](../output/eda/dec07/calibration/metrics.json) · [Calibration methods and humidity-stratified errors](../output/eda/dec07/calibration/report.md)


## Findings that changed the design

1. **National archive depth and local PM2.5 support differ.** The volume chart covers 37 archive years, while the Chicago PM2.5 monitor chart starts later and varies by method. We use a fixed Chicago venue cohort with overlapping hours for scheduling decisions.
2. **Polling cadence and device report cadence differ.** The median distinct device interval was 239.0 seconds in the campaign and 3,600.0 seconds in the trial. We retain separate cohorts, deduplicate by device timestamp, and require distinct responses with sufficient hourly coverage.
3. **AirNow station-hour slots can be blank, AQI-only or revised.** We keep explicit status fields and use the latest complete snapshot so an earlier concentration cannot silently fill a withdrawal.
4. **Some parks share a monitor and coverage varies by distance.** We show assignments and gaps alongside comparisons, combine shared monitor series for episode counts, and report nearby primary and exploratory validation separately.


## Reproduce and refresh

The aggregate [EDA snapshot](../output/eda/dec07/snapshot.json.gz) and its checksum preserve the inputs used to draw each new chart. The [EDA notebook](../analysis/eda/final_eda.ipynb) can regenerate the report without warehouse access.

| Snowflake dataset | Query ID | SQL SHA-256 |
| --- | --- | --- |
| chicago | 01c8e0fa-020a-375c-0013-ceb200034d6a | 052a59f25d5f6fd970f668f3cf9f3b35b7431692366cc2cf0c0a8c08f6f30a0b |
| epa | 01c8e0f8-020a-533d-0013-ceb20003a16a | 673933192c32c27eb4529ae9ef47ea0461ccdc0a40f595ce7225cffd46e7e510 |
| live | 01c8eb61-010a-375c-0013-ceb2000443ea | 3bde04462bbaa71874c36f0c702d00144275815baa0768a4b5c921814426a5e5 |

```sh
.venv/bin/python -m analysis.eda.study --snapshot output/eda/dec07/snapshot.json.gz
```

To refresh the live sections after the campaign, allow the final GCS snapshots to load through Silver. Run S17 again with a new calibration snapshot, then run this study with --extract, --refresh-from pointing to this EDA snapshot, a new --snapshot path, --calibration-metrics pointing to the new S17 metrics, and --cutoff-utc 2026-12-10T06:00:00+00:00. The historical profile can be reused while the reconciled archive remains the same.

