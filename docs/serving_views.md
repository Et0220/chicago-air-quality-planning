# S20 Snowflake serving views

Streamlit and MCP query the seven views in `AIR_QUALITY.SERVING` with
`APP_READER` and warehouse `AQ_XS`. The first historical release publishes
the S19 comparison of five park locations and four monitor series over 411
Chicago dates from February 1, 2025 through April 30, 2026.
The two live views read Silver when queried.

| View | One row per | Main columns |
| --- | --- | --- |
| `VENUE_WINDOW_SUMMARY` | Venue, session, year, season and day-type scope | Venue and EPA monitor labels, distance, shared-monitor flag and representative, local session bounds and zone, first and last date, paired dates, observed and elevated hours, elevated fraction and threshold, daily-window mean and median PM2.5 |
| `VENUE_SEASON_DISTRIBUTION` | Venue, session, year, physical season and day-type scope | Venue, monitor and coverage labels, date range, sample dates and hours, PM2.5 mean and the 10th, 25th, 50th, 75th and 90th percentiles of daily session means |
| `PAIRED_WINDOW_DIFF` | Venue or canonical venue pair, comparison type, year, season and day-type scope | Both venue and monitor labels where applicable, assignment distances, shared flags, date range, paired dates, mean and median difference, 25th/75th percentiles, counts below, above and tied at zero |
| `EPISODES` | Distinct monitor series and episode start | Representative key, all member venue keys and names, shared flag, UTC start and exclusive end, Chicago start date and year, observed duration, peak, threshold, flags for missing adjacent hours |
| `LIVE_SENSOR_LATEST` | PurpleAir campaign sensor | Coordinates from the accepted hour, last accepted UTC and Chicago hour, corrected PM2.5 and display value, CF1, sample counts and completeness, latest closed grid hour and quality, processing time, method, age and freshness |
| `AIRNOW_LATEST` | Chicago-area AirNow PM2.5 site with at least one usable historical value | Station identity and coordinates, latest UTC and Chicago hour, usable hourly PM2.5, preliminary NowCast AQI and quality flags, source retrieval time, method, age and freshness |
| `COVERAGE` | One of the ten S18 venues | Activity point, coordinates, nearest/mapped EPA monitor and distance, historical status, dates with sufficient data at the assigned monitor, cohort inclusion and shared dates, AirNow and PurpleAir assignments and distance |

Historical rows carry `RELEASE_ID`. The coverage view also carries the
source S19 query ID, source snapshot time and publication time. The schedule
uses `America/Chicago` and half-open windows [06:00, 09:00) and [16:00, 19:00).
PM2.5 and signed differences are in µg/m³. Each day receives equal weight
in the session statistics. Elevated hours exceed 35 µg/m³.

For an overall result, filter `CALENDAR_YEAR IS NULL`, `SEASON = 'All'`
and `DAY_TYPE = 'All'`. A specific year uses the Chicago local calendar
year. A specific season uses `Winter`, `Spring`, `Summer` or `Fall`.
Day-type values are `All`, `Weekday`, `Weekend`, and the full names
`Monday` through `Sunday`. A row's day type refers to the Chicago local
date. The current release has 321 matched dates in 2025 and 90 in 2026.
The season
distribution view includes the four physical seasons. The scope filters
select one aggregation per venue and session. Sample dates and counts
reflect the frozen common-date cohort at that scope.

`PAIRED_WINDOW_DIFF.COMPARISON = 'afternoon_minus_morning'` gives the
within-venue difference. The `morning` and `afternoon` comparison types
give the difference between `VENUE_KEY` and `COMPARISON_VENUE_KEY` on the
same date and in the same session. Each pair uses one lexicographic
orientation. `afternoon_shift_difference` subtracts the two per-venue
afternoon-minus-morning shifts. Day counts report the sign of the difference.

Garfield Park and Douglass Park share EPA monitor `17-031-6005-88101-03`.
Both venue summaries retain their distances and set `SHARED_MONITOR`.
The episode view and between-monitor comparisons use one series for both.
The episode filter can match either park in `VENUE_KEYS`. For a coverage
gap, `EPA_MONITOR_KEY` is null and the nearest candidate remains visible.
For venues outside the S19 cohort, use `IN_HISTORICAL_COMPARISON` to
explain the absence of historical summary rows.

The live age measures minutes since the end of the displayed observation
hour. The serving freshness limit is 120 minutes. An accepted PurpleAir
hour can precede a newer closed hour that failed QC. The view exposes
`LATEST_CLOSED_HOUR_ELIGIBLE`, flags and `FRESHNESS_STATUS` so a client
can show that distinction. `PM25_DISPLAY_UG_M3` floors the corrected
estimate at zero for display. For AirNow, the latest site hour preserves
missing and withdrawn values. The preliminary NowCast AQI is separate
from the raw hourly concentration. Live fields can be stale even for
sites with a nearby configured assignment.

## Example queries

```sql
USE ROLE APP_READER;
USE SECONDARY ROLES NONE;
USE WAREHOUSE AQ_XS;
USE DATABASE AIR_QUALITY;
USE SCHEMA SERVING;

SELECT venue_name, session_window, mean_pm25_ug_m3,
       paired_days, epa_distance_km, shared_monitor
FROM venue_window_summary
WHERE calendar_year IS NULL AND season = 'All' AND day_type = 'All'
  AND venue_key IN ('portage_park', 'humboldt_park', 'marquette_park')
ORDER BY venue_name, local_start;

SELECT venue_name, paired_days, mean_diff_ug_m3, days_lower, shared_monitor
FROM paired_window_diff
WHERE calendar_year IS NULL AND season = 'All' AND day_type = 'All'
  AND comparison = 'afternoon_minus_morning'
ORDER BY venue_name;

SELECT epa_monitor_key, venue_names, start_utc, end_exclusive_utc, observed_hours
FROM episodes
WHERE ARRAY_CONTAINS('douglass_park'::VARIANT, venue_keys)
ORDER BY start_utc;

SELECT c.venue_name, p.pm25_display_ug_m3, p.observed_hour_utc AS pa_hour_utc,
       p.freshness_status AS pa_freshness,
       a.preliminary_nowcast_aqi, a.observed_hour_utc AS airnow_hour_utc,
       a.freshness_status AS airnow_freshness
FROM coverage c
LEFT JOIN live_sensor_latest p ON c.purpleair_sensor_id = p.sensor_id
LEFT JOIN airnow_latest a ON c.airnow_site_id = a.airnow_site_id
WHERE c.venue_key = 'marquette_park';
```

Use bound values for app filters. Direct MCP query access can use these
seven qualified view names as its allowlist. The application principal
needs the role grant when its Snowflake identity is provisioned. S20
verified the role using the project operator's Snowflake login and with
secondary roles disabled.

## Publication and verification

The [S19 snapshot](../output/scheduling/primary/snapshot.json.gz) and its
S18 mapping are hash checked before publication. A transaction stores the
historical release, daily window pairs, monitor assignments and episodes,
then reconciles the views against S19. A release pointer selects the most
recent committed version. Querying the historical views reads the compact
release tables in `SERVING_DATA`. The role grants cover usage of the
database, serving schema and warehouse, and select on the seven secure
views. This implements Snowflake's separate grants for parent objects and
views. [Snowflake access control](https://docs.snowflake.com/en/user-guide/security-access-control-privileges).

```sh
.venv/bin/python -m warehouse.serving --deploy
.venv/bin/python -m warehouse.serving
```

The first command creates the view contract and publishes the snapshot.
The second checks the existing publication under `APP_READER` and runs
three representative queries per view with result caching disabled.
Reported elapsed time includes statement execution and fetching its result
on the already running XS warehouse. The verified run executed 21 queries,
with a maximum of 2.47 seconds. The publication replay kept the same release
ID and row counts. All four example queries also passed under `APP_READER`.
[Deployment](../output/serving/deployment.json) ·
[Replay](../output/serving/replay.json) ·
[Verification and timings](../output/serving/verification.json) ·
[Example query results](../output/serving/query_examples.json).
