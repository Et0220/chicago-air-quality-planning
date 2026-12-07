# S18 — Chicago venue coverage and session windows

The December 5, 2026 coverage snapshot includes ten approved Chicago parks.
Five have a historical EPA PM2.5 monitor within 5 km, four have a monitor
within the exploratory 5–10 km band, and Jackson Park has a historical
coverage gap. The nine mapped parks use four distinct AQS monitors.
Snowflake stores all ten venues in `AIR_QUALITY.ANALYTICS.DIM_VENUE`.

## Venue points and source coverage

Each park uses a fixed outdoor activity point or a nearby landmark for
distance calculations. The Ping Tom point anchors the riverfront by the
boathouse. These are park-level analysis proxies. The retained city export
rows contain the original geometry, park number, and facility ID. The venue
CSV stores the coordinate fields, city dataset link, and full export hash.
[Chicago Park District facility data](https://data.cityofchicago.org/d/eix4-gf83).

The table gives straight-line distance in km. EPA dates count the days with at
least two usable hours in each window at the selected monitor and coordinates.
For Jackson Park the table shows distance to the nearest eligible candidate
for context and leaves EPA and AirNow assignments empty in the mapping.

| Park | Activity point | EPA km | EPA paired dates | AirNow km | PurpleAir km |
| --- | --- | ---: | ---: | ---: | ---: |
| Lincoln Park | Southfield | 7.76 | 514 | 7.86 | 4.73 |
| Portage Park | East football/soccer field | 1.71 | 554 | 1.71 | 4.46 |
| Humboldt Park | Artificial turf field | 2.09 | 514 | 2.23 | 1.67 |
| Garfield Park | Northwest football/soccer field | 2.89 | 454 | 2.89 | 3.88 |
| Douglass Park | West football/soccer field | 4.18 | 454 | 4.17 | 1.28 |
| Grant Park | Central plaza | 9.46 | 514 | 9.59 | 5.88 |
| Ping Tom Memorial Park | Boathouse riverfront anchor | 9.49 | 514 | 9.49 | 5.04 |
| Washington Park | Central football/soccer field | 9.97 | 446 | 9.79 | 5.29 |
| Jackson Park | Southwest football/soccer field | 10.84 (gap) | — | 10.79 (gap) | 7.20 |
| Marquette Park | Fitness course | 2.42 | 446 | 2.10 | 3.51 |

[Venue coordinates](../analysis/venues.csv) ·
[Facility source rows](../output/venues/cpd_facility_evidence.csv) ·
[Assignments, IDs and counts](../output/venues/venue_monitor_mapping.csv).

## Session and matching rules

The morning window is **[06:00, 09:00)** and the afternoon window is
**[16:00, 19:00)** in `America/Chicago`. Both use local clock time with
daylight saving applied from UTC. The project counts an hour as elevated
when PM2.5 **exceeds 35 µg/m³**. The threshold defines an analytical event
for this project. The policy lives in [config](../config/venues.yaml).

For each source, select the nearest eligible location by Haversine distance.
Break ties by source ID and coordinates. Apply the primary band at ≤5 km,
the exploratory band at >5–10 km, and a coverage gap beyond 10 km.

- **Historical EPA.** Use 88101 hourly observations in the Chicago warehouse
  slice with standard PM2.5 units, a nonnegative value, hour alignment, and
  no superseded-method flag. Require 30 local dates with at least two usable
  hours in each approved window at the same monitor and coordinates. This
  minimum is a project coverage screen. Group coordinates rounded to five
  decimals to tolerate small representation differences. All four assigned
  monitor keys appear in the [S07 listing](../output/aqs/chicago_pm25_monitors.csv).
  Their qualifying paired dates span portions of October 2024–April 2026.
- **AirNow.** Use the last closed, usable, present raw PM2.5 concentration
  hour per site within 72 hours before extraction. Preserve the AirNow
  source ID and preliminary data status.
- **PurpleAir.** Use the latest closed, accepted hour per campaign sensor
  within 72 hours before extraction. Require usable outdoor reports with a
  single location at five decimal places among the recorded contributors.

The AirNow and PurpleAir assignments summarize the frozen data available at
extraction. The selected records have an observation hour starting December 5
at 14:00 Chicago time (20:00 UTC). Serving views should show observation
timestamps and calculate freshness when queried.

## Warehouse and reproduction

The dimension stores the planning assignment from the snapshot instant,
December 5, 2026 at 16:50 Chicago time. The typed `MONITOR_KEY` and
`DISTANCE_KM` hold the historical EPA assignment. The `ATTRIBUTES` object
holds source-specific coverage, coordinates and the time-window policy.
The load preserves the existing unknown member and SCD2 history.

```sql
SELECT venue_name, monitor_key, distance_km,
    attributes:coverage:epa:status::VARCHAR AS historical_coverage,
    attributes:coverage:airnow:assigned_id::VARCHAR AS airnow_site_id,
    attributes:coverage:purpleair:assigned_id::VARCHAR AS purpleair_sensor_id
FROM AIR_QUALITY.ANALYTICS.DIM_VENUE
WHERE is_current AND venue_sk <> '0'
ORDER BY venue_name;
```

The retained snapshot reproduces the mapping and events offline.

```sh
.venv/bin/python -m analysis.venue_mapping
```

Use `--load` to replay the same events and verify the current dimension.
For new data, pass `--extract --snapshot output/venues/next/source_snapshot.json`
to preserve the original run. The snapshot records one Snowflake statement
with all candidate counts, archive commits and Silver batch identities.
The warehouse load verifies current row hashes, typed monitor assignments
and SCD2 intervals before commit, then reads back the committed rows.
Replaying the same events affected zero rows. An independent query through
the committed dimension reproduced the qualifying date counts and boundaries
for all nine mapped historical series. The warehouse, calibration and venue
test selection passed 42 tests.

[Frozen inputs](../output/venues/source_snapshot.json) ·
[Load verification](../output/venues/warehouse_verification.json) ·
[Replay verification](../output/venues/warehouse_replay.json) ·
[Historical join verification](../output/venues/historical_join_verification.json).

## S19 handoff

1. Pin the S18 mapping and the warehouse commits for the analysis. Join
   historical facts using the selected monitor key and the matching rounded
   fact coordinates. Treat the mapping as a present-day planning choice
   applied to earlier observations. Its December validity timestamp describes
   the assignment event.
2. Compare seasonal PM2.5 distributions and the afternoon-minus-morning
   difference on the same monitor and Chicago local date. Use a shared date
   range for between-venue comparisons, require at least two observed hours
   per window, and report sample count and coverage by season and day type.
   Parks that share a monitor and coordinates share the same historic series.
3. Count consecutive elevated UTC hours and episode duration. Break episodes
   at missing hours. Include the threshold, monitor distance, date range, and
   coverage status with every result.
4. Produce the S19 SQL, notebook, regression tests and findings report.
   Portage Park and Humboldt Park are suitable initial candidates for the
   demo because their primary assignments use different monitors. Compare
   their overlapping dates before deciding which window looks preferable.
