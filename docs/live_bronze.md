# S14: raw live snapshots → Dataproc → Snowflake Bronze

PurpleAir and AirNow now have a separate preprocessing and delivery path:

```text
Collectors → immutable GCS raw objects → Dataproc / PySpark
           → staging/live/bronze/batches/<batch>/*.parquet
           → AIR_QUALITY.BRONZE → AIR_QUALITY.SILVER → future Gold views
```

Cloud SQL remains the operational collection store. This pipeline reads the raw
GCS snapshots directly, including records the operational parser could not use.
EPA's existing curated pipeline and ANALYTICS facts are unchanged.

## Verified pilot — December 4, 2026

Batch `aq-live-20261204202007-668f0773` completed on Dataproc and published four
Parquet files (4,264,040 bytes). The real Snowflake load reconciled **26,335
records and 26,335 distinct record IDs**:

| Record kind | Rows |
| --- | ---: |
| PurpleAir sensor reports | 131 |
| AirNow pollutant slots, including blank values | 26,202 |
| Snapshot markers | 2 |

AirNow's one raw file contains 4,367 site rows; the six-slot expansion accounts
for all 26,202 rows. The 1,512 identifier-format flags are retained observations,
not discarded rows. Both snapshots completed framing. Repeating publication
returned `already_published`; repeating the warehouse load returned `unchanged`
with one load-ledger row. See [verification evidence](../output/live/verification.json).

The standalone Bronze schema, typed views, dedicated loader role, storage
integration and prefix-restricted GCP grant are deployed. This original evidence is a manually executed pilot. The December 4 hourly
controller deployment and its later verification are recorded under
`output/live/deployment_20261204/`; do not infer current batch counts from the
26,335-row pilot alone.

Validation: 157 Python tests passed (four optional PostgreSQL integration tests
skipped), 19 Terraform mock tests passed, and Ruff lint/format checks passed.

## Hourly deployment — December 4, 2026

The hourly controller is **enabled** at `50 * * * *` UTC, after AirNow's `:40`
collection. PurpleAir remains on the approved three-minute schedule. The final
deployment passed 176 Python tests (four optional database tests skipped),
23 Terraform mock tests, and Ruff checks; the post-apply Terraform plan showed
no changes.

Cloud execution `aq-live-sync-m68dd` recovered an interrupted preparation and
completed Dataproc publication plus Snowflake loading in **202.61 seconds**:
five PurpleAir and five AirNow snapshots, **131,120 rows**. Replaying the load
returned `unchanged`; together with the original pilot, the warehouse contained
157,455 unique records across 12 snapshots at that checkpoint. This small
preflight predates the regular 200-snapshot batch and is not a backlog-cleared
claim. Deployment reports and the subsequent Scheduler-triggered verification
are under `output/live/deployment_20261204/`.

The final image's Scheduler-triggered execution `aq-live-sync-2588t` then
processed **200 snapshots / 119,165,156 raw bytes** (81 PurpleAir, 119 AirNow),
published and loaded **3,126,744 records**, and finished in **796.69 seconds**.
Replay returned `unchanged`. The independent warehouse check at 21:51 UTC
found **3,284,199 rows and distinct record IDs**, 212 snapshots, four AirNow
receipt-backed snapshots, three load-ledger rows and no incomplete snapshots.
The natural minute-50 execution was also observed starting through the
Scheduler identity. The remaining archives continue in later bounded cycles;
the [deployment summary](../output/live/deployment_20261204/summary.json) records
the measured backlog and the exact scope of these checks.

## Layer boundary

The driver frames bounded JSON/CSV files with Python's standard library. This
preserves quoted multiline CSV fields and deterministic physical row ordinals
without Python worker UDFs. PySpark uses native expressions for field mapping,
numeric conversion, UTC timestamps, parse flags, stable hashes and Parquet
output. Each original snapshot is generation-pinned and checksum-verified.

Bronze does **not** perform analytical deduplication, quality exclusion, hourly
aggregation, humidity correction or latest-revision selection. Negative values,
null values, invalid source strings, repeated reports and malformed records
remain traceable. Failed casts produce null typed values plus parse flags; the
original values remain in `raw_record` and the immutable GCS file. Unreadable
files produce an exception and a snapshot marker, never an apparent empty
successful snapshot. `framing_complete` does not certify analytical quality.

The inherited project AirNow identifier contract expects 9 or 12 digits. Other
formats are retained and flagged, including international/non-AQS identifiers;
this flag is not evidence that the source observation itself is invalid.
Downstream Chicago/AQS matching must apply its own geographic and identity rules.

Snowflake stores all records in `BRONZE.LIVE_RECORD`; typed views expose:

| View | Grain and interpretation |
| --- | --- |
| `PURPLEAIR_READING` | Retrieval snapshot × physical sensor row; repeated reports survive. |
| `AIRNOW_OBS` | Retrieval snapshot × physical site row × one of six pollutants; even blank pollutant values survive. Full source geography is retained. |
| `LIVE_SNAPSHOT` | One record per retrieval snapshot, including row counts, source version, retrieval-time basis and framing completeness. |
| `LIVE_EXCEPTION` | Framing exceptions and observations with parse errors. |

The record identity combines contract version, snapshot identity, physical row
ordinal and pollutant. A delivery retry does not insert the same record twice.
An identical report in a different source snapshot remains a separate Bronze
record. `LIVE_LOAD_BATCH` records each committed warehouse load.

## AirNow revisions and withdrawals

The collector now writes immutable retrieval receipts under
`raw/airnow/_receipts/dt=<retrieval-date>/hh=<hour>/`. A receipt identifies the
raw URI/generation, observation hour and retrieval time. This is necessary
because the existing content-addressed archive reuses a raw object when values
change A → B → A. Three receipts preserve that sequence even though there are
only two distinct raw files. Receipts are written after archiving and before
operational parsing, so an operational SQL failure does not erase raw evidence.

For pre-receipt archives, the loader labels the timestamp
`legacy_first_retrieval` or `gcs_creation_time`. Historical retrieval sequences
cannot be reconstructed from those objects alone. The receipt-enabled AirNow
collector was deployed and verified on December 4, 2026. PurpleAir already
archives each successful poll separately.

Silver now selects eligible complete snapshots by retrieval order, handles
missing sites/pollutants and withdrawals explicitly, and preserves AirNow's
preliminary status. It never treats the last non-null value as the latest
observation. The controller refreshes Silver before normalization and after
new Bronze loads, including sensor QC, sampled hourly completeness and EPA
correction. See [methods](purpleair_methods.md) and the later deployment evidence
under `output/silver/deployment_20261204/`. Silver changes are transactional,
and its mutex uses the same confirmed-dead-owner recovery safeguards.

## Commands

Use the existing Python 3.15 environment and digest-pinned S12 Spark image.
GCS and Dataproc both use Application Default Credentials; the new path does not
require an interactive gcloud credential for each batch. Set
`AIR_QUALITY_SPARK_IMAGE` in the ignored `.env` to the image digest recorded in
the S12 submission evidence.

```sh
# Read-only discovery. Old observation hours with newly archived revisions count
# as new inputs; there is no lossy event-time watermark.
.venv/bin/python -m spark.cloud_live plan --max-files 2

# Asynchronous, bounded Spark submission. Use --source to select one source.
.venv/bin/python -m spark.cloud_live submit --max-files 2 --ttl-minutes 10

# Once Dataproc reports SUCCEEDED, validate and publish the exact output files.
.venv/bin/python -m spark.cloud_live finalize --batch <batch-id>

# Render SQL without connecting. Bootstrap once using ACCOUNTADMIN.
.venv/bin/python -m warehouse.live prepare
.venv/bin/python -m warehouse.live bootstrap

# Grant the returned STORAGE_GCP_SERVICE_ACCOUNT its Terraform-defined read role
# before loading. The role includes staging/live/bronze/, not raw source files.
.venv/bin/python -m warehouse.live load --batch <batch-id>
.venv/bin/python -m warehouse.live load --batch <batch-id>  # unchanged

# Reconcile/load every published batch, including earlier delivery failures.
.venv/bin/python -m warehouse.live sync
```

Configure Snowflake account and **LOGIN_NAME** (which may differ from the user
object name) in `.env`. `AIR_QUALITY_SNOWFLAKE_BRONZE_SCHEMA` defaults to `BRONZE`.
The loader uses the dedicated `AQ_LIVE_LOADER` role and `AQ_LIVE_GCS_READ`
integration. Set Terraform's `snowflake_live_storage_service_account` from that
integration's generated identity. This is separate from S13's EPA integration.
Key-pair authentication uses `AIR_QUALITY_SNOWFLAKE_PRIVATE_KEY_FILE`; neither
the key nor `.env` belongs in Git or a submission bundle.

Initial operating cadence is an **hourly batch**, with freshness measured as
schedule delay plus queue, Spark and load duration. The former ≤15-minute S14
target is superseded. The `warehouse.live_pipeline` controller connects those
steps in the existing `aq-live-sync` Cloud Run job. Its enabled cron is
`50 * * * *` UTC, after the AirNow `:40` collector. The deployment evidence
records the cloud preflight and final scheduler state.

## Hourly controller and operational recovery

The controller uses the existing `aq-sync` GCP identity and a dedicated
`AQ_LIVE_SERVICE` Snowflake service user with only `AQ_LIVE_LOADER`. Its key is
in the existing `aq-snowflake-creds` Secret Manager secret, injected through a
pinned numeric version as `AIR_QUALITY_SNOWFLAKE_CREDENTIALS_JSON`. Personal
administrator keys are not included in the container or cloud secret. Service
credentials are rejected for schema bootstrap or a different loader role.

Each cycle first delivers published-but-unloaded commits, then resumes an
unfinished normalization or submits one new batch. Batch limits are **200 raw
snapshots / 200 MB**, a 20-minute Dataproc TTL and a 55-minute Cloud Run task
limit. Recent two-hour retrievals are selected first, fairly across both
sources; remaining capacity drains older snapshots in retrieval order. Old
observation hours with a new retrieval still count as new inputs. A backlog is
reported separately from current-data freshness, not described as completed.

Submission state and manifests are persisted under `_runs/<batch>/` before
submission, so restarting a container does not lose recovery state. A timed-out
Dataproc POST is recovered with the original batch/request identity. Failed
batches do not mark source snapshots as published. An interrupted warehouse
load remains eligible on the next cycle; its transaction/ledger prevents a
second delivery after a committed load. Controller reports live in
`staging/live/bronze/_controller/<execution>.json` and Cloud Logging.

A generation-checked controller lease prevents overlapping executions. A dead
Cloud Run owner must be observed completed for at least 12 minutes before its
lease and matching warehouse mutex can be reclaimed; this exceeds the SQL
statement and queue timeouts. An active, unknown, or differently owned lock is
never stolen. Legacy manually submitted batches need their original submission
record and the documented explicit recovery commands. Missing raw evidence or
an authorization error is never treated as an empty successful batch.

AirNow stores each receipt's JSON in object metadata as an index. Discovery
uses it only if its MD5 matches the immutable object's checksum; otherwise it
reads the original bytes. This avoids thousands of receipt GET requests on
every cycle. A legacy retrieval preceding the first receipt is retained as
its own snapshot when the same raw object is fetched after rollout.

## Publication, retries and reconciliation

Discovery scans immutable raw object/receipt identities against published
commit manifests. It does not advance an event-time watermark past late data.
Source selection alternates between PurpleAir and AirNow so one backlog does
not starve the other. The manual CLI default is 100 snapshots / 100 MB per batch;
each individual raw file is capped at 20 MB. Large backfills use repeated runs.

Source snapshots are copied with generation preconditions into the scratch
bucket. Spark verifies bytes/checksums, writes Parquet, reads it back and checks
counts by snapshot and record type plus record-ID uniqueness. Only successful,
reconciled results are copied to the data bucket and published under
`staging/live/bronze/_commits/<batch>.json`. Failed or partial runs publish no
commit and therefore advance no incremental progress.

Publication holds a generation-checked global lock. A failed submission retains
its state under `output/live/<batch>/`. After the submit process exits, use:

```sh
.venv/bin/python -m spark.cloud_live release-failed --batch <batch-id>
```

This requires a FAILED/CANCELLED Dataproc batch, or a preparation that the API
confirms never created a batch. Authentication/permission errors and live
batches cannot release the lock. Fix the failure, then submit again.

Snowflake verifies the commit and every live output generation/checksum, COPYs
only exact committed filenames, and reconciles snapshot counts. Temporary DDL
runs before the transaction. The append-only MERGE and load ledger then commit
atomically, with a final GCS verification. The loader serializes writers with
a separate lock; standard-table primary keys alone do not enforce uniqueness.
Replaying an already loaded batch verifies the ledger and existing counts
without another COPY. A conflicting payload for an existing identity fails.

## Verification

`tests/test_live_bronze.py` executes actual local Spark/Parquet round trips and
covers duplicates, malformed rows, blank readings, negative values, IDs with
leading zeros, multiline CSV, timestamps, revision identities and late inputs.
`tests/test_live_warehouse.py` checks manifest isolation, exact COPY scope,
transaction rollback and replay. `tests/test_airnow_collect.py` verifies A → B → A
receipts. Live cloud evidence is saved under `output/live/`; unit tests do not
substitute for a Dataproc run or a Snowflake load.

Reference APIs: [Dataproc batch resources](https://googleapis.github.io/google-api-python-client/docs/dyn/dataproc_v1.projects.locations.batches.html),
[Snowflake COPY](https://docs.snowflake.com/en/sql-reference/sql/copy-into-table),
[key-pair authentication](https://docs.snowflake.com/en/user-guide/key-pair-auth).
