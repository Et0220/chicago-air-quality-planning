# Initial quality and coverage findings

See the [final EDA report](eda_final.md) for the reconciled national archive,
Chicago monitor coverage, and the latest frozen live profile and validation.

Baseline: **2026-12-04 22:01:48 UTC**. Reproduce with
`.venv/bin/python -m analysis.quality --output output/quality/baseline.json`.
The saved report freezes the three Bronze commits visible at that instant and
records query IDs. Subsequent hourly loads can legitimately increase coverage.
These are initial findings, not completion of the full S25 spatial/cross-source
validation study.

## PurpleAir: sampling regimes must be separated

| Loaded cohort | Retrieved rows | Distinct reports | Sensors | Median report interval |
| --- | ---: | ---: | ---: | ---: |
| Current three-minute campaign | 220 | 220 | 20 | 131.5 seconds |
| Earlier trial | 9,741 | 9,712 | 134 | 3,600 seconds |

The current campaign's loaded reports span 21:02:52–21:34:08 UTC. None fails the
humidity, channel, report-age or provisional A/B checks in this baseline. It is
too early in loaded coverage to accept a full hourly estimate. Native report
updates and poll intervals differ, so a three-minute request interval does not
imply exactly three minutes between unique report timestamps.

Earlier trials have 709 missing-humidity rows (7.28%), 74 missing-channel rows
(0.76%), 171 stale/invalid-clock rows (1.76%) and 1,511 provisional A/B failures
(15.51%). Reasons overlap. There are 29 repeated deliveries and no conflicting
measurement keys. The maximum raw A/B mean is 6,250.9 µg/m³; its presence does not
establish a real pollution event. The old cohort's A/B-gap 95th percentile is
4,924.45 µg/m³, versus 2.505 in the current cohort.

**We found different sampling intervals and severe old-cohort A/B disagreement,
so we separated cohorts, deduplicated report timestamps and retained explicit
QC flags instead of pooling every retrieved row into an hourly mean.**

Seven campaign sensors have 11 distinct fresh reports but only six three-minute
report-time bins. Native two-minute device updates alias against the three-minute
polling schedule. **We found this timing artifact, so completeness bins use the
earliest response time for each unique report; event-hour assignment still uses
the report timestamp.** Distinct-report and 35-minute span requirements remain.

## AirNow: a pollutant slot is not a concentration

The baseline contains 38 Chicago-box stations and 85 distinct observed UTC
hours, with gaps, between November 6 and December 4. Each pollutant has 4,750
retrieved slots and 3,230 distinct station-hours. This is loaded coverage, not
proof of continuous source availability; a raw-snapshot backlog is still draining.

| Pollutant | Non-null concentration slots | AQI-only slots | Blank slots | Negative concentration slots |
| --- | ---: | ---: | ---: | ---: |
| PM2.5 | 2,614 | 10 | 2,126 | 21 |
| PM10 | 455 | 16 | 4,279 | 0 |
| Ozone | 485 | 22 | 4,243 | 0 |
| NO₂ | 123 | 0 | 4,627 | 0 |
| SO₂ | 366 | 0 | 4,384 | 0 |
| CO | 0 | 0 | 4,750 | 0 |

No repeated logical keys occur inside a single snapshot in this baseline.
Across retrievals, 5 PM2.5, 14 PM10, 3 ozone, 1 NO₂ and 3 SO₂ station-hour keys
change concentration/unit/AQI values. This counts changed keys, not independent
new observations or a measured bias.

**We found many explicit empty slots and later revisions, so Silver distinguishes
blank, AQI-only and withdrawn observations, and selects the latest complete
snapshot without resurrecting an earlier non-null concentration.**

## EPA: the partial latest year cannot establish seasonality

At baseline, Snowflake contains 6,988,009 reconciled EPA rows from the 2026 pilot,
only 0.77% of the 907,024,502-row national catalog. No duplicate monitor-hour
keys were found. The Chicago PM2.5 monthly query contains these archive rows:

| 2026 month | Rows | Screened mean PM2.5, µg/m³ |
| --- | ---: | ---: |
| January | 16,936 | 6.91 |
| February | 15,383 | 10.34 |
| March | 16,363 | 9.17 |
| April | 16,335 | 6.54 |
| May | 23 | 6.37 |

The 23 May rows do not represent a month. Means weight available monitor-hours
and are descriptive, not population exposure estimates. The coverage report
lists 23 Chicago PM2.5 monitor keys; coordinates and identifiers remain on facts.
All loaded facts currently resolve to unknown site/monitor dimension history:
the available listing's effective date is later than these observations.

**We found partial seasonal coverage, so historical scheduling conclusions wait
for complete archive years and monitor-month coverage checks.**

After the 2025 backfill completed on December 4, the verified national warehouse
scope increased to 37,877,005 rows. Chicago parameter 88101 is represented in all
12 months of 2025: 190,787 observations and 19–23 monitor keys per month. This
establishes full-year calendar coverage, not complete hourly coverage at every
monitor. The frozen baseline above remains unchanged; the later
[year/month evidence](../output/history/coverage_after_2025.json) records the
expanded scope, eligible rows and exclusions.

The December 5 final reconciliation expands the national warehouse to all
907,024,502 catalog rows across 1990–2026, with 2026 still partial. In the
Chicago study area, PM2.5 parameter 88502 has 962,993 rows in 265 represented
months from January 2003 through January 2025; parameter 88101 has 1,202,659
rows in 202 represented months from November 2008 through May 2026. The latter
includes 240,393 method-advisory rows and 11,241 negative rows, leaving 951,025
eligible rows under the documented screen. Calendar coverage and these totals
do not prove complete hours at every monitor. See the
[final month/pollutant evidence](../output/history/coverage_final.json).

**We found that Chicago hourly PM2.5 begins later than the national archive,
so PM2.5 analyses must select supported parameter/year ranges and apply the
quality flags before comparing seasons or venues.** A 1990 start for other
pollutants does not establish Chicago PM2.5 coverage in the 1990s.

**We found absent historical dimension versions, so analytical views preserve
the fact's original identifiers/coordinates and expose unknown history rather
than discarding facts through an inner join.**

Full spatial matching, cross-source calibration, final venue coverage and the
72-hour campaign acceptance review remain subsequent work. The initial evidence
does not establish those results. Silver rules and verification commands are in
[the methods document](purpleair_methods.md).

The loaded EPA pilot ends before the November/December live observations, so
there is no contemporary EPA–PurpleAir validation overlap in this baseline.
Historical backfill improves historical scheduling coverage; it does not create
contemporary calibration pairs. AirNow can supply preliminary overlapping hours
as its delayed observations and the live Bronze loads arrive.
