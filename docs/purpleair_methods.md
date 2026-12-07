# Silver hourly methods

The raw → Dataproc/PySpark → Snowflake Bronze route remains the source of record.
`python -m warehouse.silver refresh` transforms committed Bronze batches into
`AIR_QUALITY.SILVER` using native Snowflake SQL. The hourly live controller runs
this refresh before normalization and again after loading new Bronze data.

## PurpleAir

`PA_REPORT` has one row per sensor and exact UTC report timestamp. Repeated
retrievals do not increase sampling completeness. Conflicting measurements at
the same key are flagged; the earliest response supplies a deterministic audit
representative. Each row retains its source record, snapshot, object generation,
retrieval range and rejection reasons. All retrievals remain in Bronze.

The approved campaign is 20 named sensors, every three minutes, from
2026-12-04 21:00 UTC until 2026-12-10 06:00 UTC. Earlier hourly trials are a
separate cohort. Report-level acceptance requires both nonnegative CF1 channels,
outdoor status, humidity in [0,100], report age in [0,180] seconds, valid parsing
and clocks, no conflicting duplicates, and the project's provisional A/B screen:
absolute difference ≤ max(5 µg/m³, 20% of their mean). Missing humidity is not
imputed. This additional screen is a project choice, not an EPA threshold.

`PA_HOURLY` has one row per sensor and UTC hour, including empty campaign hours.
An accepted, closed hour needs ≥17 distinct valid reports, ≥17 occupied
three-minute response-time bins and ≥35 minutes between its first and last valid report.
Completeness is min(1, occupied valid bins / 20). The earliest response for each
unique report supplies its bin. Report timestamps still assign the UTC hour.
This avoids aliasing native two-minute device updates against three-minute polls. These are sampled hourly estimates;
they are not continuous measurements. Historical hourly trials remain visible
with `unsupported_sampling_regime`, and cannot pass this campaign's rule.

The hourly channel means are rejected when their absolute difference is ≥5
µg/m³ **and** their difference divided by the A/B mean is ≥70%. EPA's published
method aggregates to an hour before applying its extended US-wide correction.
Our completeness and missing-humidity requirements differ from the Fire and
Smoke Map implementation. See [EPA's methods overview](https://www.epa.gov/air-sensor-toolbox/technical-approaches-sensor-data-airnow-fire-and-smoke-map)
and [EPA's 2024 presentation](https://www.epa.gov/system/files/documents/2024-10/wed130_sensors_evans.pdf).

Let x be the accepted hourly A/B CF1 mean and RH the same reports' mean humidity:

* L = 0.524x − 0.0862RH + 5.75.
* Q = 0.000421x² + 0.392x + 3.44.
* x < 570: L; 570 ≤ x < 611: (0.0244x − 13.9)Q + (1 − (0.0244x − 13.9))L;
  x ≥ 611: Q.

These are the CF1 equations in [Barkjohn et al. (2022)](https://www.mdpi.com/1424-8220/22/24/9669).
The [2024 correction notice](https://www.mdpi.com/1424-8220/24/24/7871)
addresses comparison/figure errors and does not replace these equations.
Negative corrected analytical values are retained and flagged. Only the display
column in `PA_HOURLY_ACCEPTED` clips to zero. Ineligible hours have a null
`pm25_corrected`; `correction_candidate` is diagnostic only.

## AirNow

`AIRNOW_HOURLY` uses station × pollutant × UTC snapshot hour. It covers the US
Chicago study box (41.3–42.5° N, −88.5 to −87.0° longitude), with scope changes
flagged. For each affected hour it selects the latest nonempty, completely framed
snapshot by retrieval time, then object generation and snapshot ID. A later
retrieval of an earlier value legitimately restores that value. Late ingestion
does not supersede a more recent retrieval. Incomplete and empty snapshots are
excluded and exposed in `AIRNOW_HOUR_STATUS`.

New nulls and missing stations remain null: an earlier concentration is never
carried forward. `blank_slot`, `aqi_only`, `withdrawn_value`, `site_absent` and
`present` distinguish different meanings. Repeated keys within a snapshot are
flagged and excluded. Concentration and AQI usability are separate. Negative
concentrations remain visible but unusable; unknown units are flagged. Gases
convert ppm to ppb, PM retains µg/m³. AQI is never substituted for concentration.
AirNow remains preliminary; all prior versions remain in Bronze.

## Reproducibility and recovery

`PROCESSED_BATCH` records immutable Bronze commit hashes and generations. A code
or policy fingerprint change recomputes the loaded scope. Otherwise only newly
affected report keys and AirNow hours are rebuilt; the small campaign-hour grid
also updates when hours close. Staging occurs before a single transaction that
merges all four tables and the ledger. Unchanged row hashes avoid updates.
Hourly averages cast input measurements to `NUMBER(30,8)` before aggregation;
this precision exceeds the source's reported measurement precision and prevents
parallel floating-point summation from generating false change hashes. The
original source values remain in Bronze and canonical report columns.

`--as-of` controls hour closure and the grid, not source time travel. UTC keys
keep the two repeated local hours at daylight-saving transitions distinct.
The controller's GCS lease and separate Silver mutex serialize refreshes. A
confirmed dead cloud owner is recoverable only after the SQL timeout drain
period; another owner's mutex is never removed.

`python -m warehouse.check_silver` exercises the real SQL in a disposable schema:
sampling completeness, duplicates/conflicts, QC screens, negative corrections,
withdrawals, A→B→A, late arrivals, malformed/empty snapshots, replay, transaction
rollback, DST and correction branches. Its evidence is
`output/silver/history_check.json`. Production refresh reports live under
`output/silver/runs/` and GCS `staging/live/bronze/_silver/`.

EPA facts remain in `ANALYTICS`; `SILVER.EPA_CHICAGO_ANALYSIS` exposes them with
an explicit unknown-dimension-history flag. Historical facts are not discarded
because current site listings lack matching historical effective dates.
