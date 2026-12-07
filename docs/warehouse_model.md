# S13: committed EPA data in Snowflake

## Current scope and evidence

The December 5 final acceptance verified **907,024,502 rows** across all
37 archive years, 1990–2025 and partial 2026. Catalog, staged CSV, curated
Parquet and warehouse counts agree for every year/pollutant. All **2,012 files**
match the committed versions; there are **zero duplicate monitor-hour keys,
null keys or incorrect fact-lineage rows**. The final uncached Chicago monthly
query took **2.508 seconds** on `AQ_XS`; the largest annual measurement was
3.308 seconds. See [national acceptance](../output/history/coverage_final.json),
[final load](../output/warehouse/aq-s12-1990-20261205220904/load_result.json),
the [completed run ledger](../output/history/latest_run.json), and the
[backfill runbook](epa_backfill.md).

The final table metadata reports **43,599,047,680 compressed bytes**
(43.599 decimal GB / 40.605 GiB), with all 907,024,502 rows present. This differs
from the 218.661 GB of staged CSV and 67.390 GB of committed Parquet because
the formats and physical encodings differ. Storage size is not a completeness
check; use the reconciled row counts and file ledger.
[Storage evidence](../output/history/snowflake_storage_final.json).
Snowflake stores table data in a compressed columnar representation; see
[its storage documentation](https://docs.snowflake.com/en/user-guide/cost-understanding-data-storage).

The original **2026 pilot** uses commit
`aq-s12-2026-20261109221230`, generation `1794262923562000`: **50 files,
514,136,327 bytes, 6,988,009 rows**. On December 4, 2026, the actual Snowflake
load reconciled all seven pollutant counts and replay returned `unchanged`.
The Chicago monthly-average query completed in **0.34 seconds**. See the
[load result](../output/warehouse/aq-s12-2026-20261109221230/load_result.json),
[replay](../output/warehouse/aq-s12-2026-20261109221230/replay.json), and
[actual SCD2/history checks](../output/warehouse/history_check.json).

The ANALYTICS schema, separate EPA storage integration and prefix-limited GCP
read grant are deployed. All currently loaded facts resolve to unknown site
and monitor dimension versions because earlier effective-date evidence is
unavailable; original source identifiers and observation attributes remain in
the facts. This is conservative history handling, not complete historical
dimension coverage. Historical backfill does not invent earlier dimension versions.

Python is **3.15** throughout. Snowflake Connector **5.2.0** was installed
and imported on Python 3.15.2. The SQL executes in Snowflake; Python controls
manifest validation, reference normalization, and transactions.

## Model and grains

```mermaid
erDiagram
    DIM_SITE ||--o{ FACT_EPA_HOURLY : site_version
    DIM_MONITOR ||--o{ FACT_EPA_HOURLY : monitor_version
    DIM_POLLUTANT ||--o{ FACT_EPA_HOURLY : observed_parameter
    DIM_DATE ||--o{ FACT_EPA_HOURLY : utc_date
    DIM_HOUR ||--o{ FACT_EPA_HOURLY : utc_hour
    DIM_SENSOR ||--o{ FACT_PA_HOURLY : sensor_version
    DIM_HOUR ||--o{ FACT_PA_HOURLY : utc_hour
    DIM_HOUR ||--o{ FACT_AIRNOW_HOURLY : utc_hour
    DIM_VENUE }o--|| DIM_MONITOR : dated_mapping
```

| Table | Grain / interpretation |
| --- | --- |
| `fact_epa_hourly` | Monitor key × UTC hour. Preserves every curated field, exact sample time, source year, file/generation, batch, and dimension surrogate keys. |
| `fact_pa_hourly` | Legacy ANALYTICS definition; live processed sensor × UTC-hour data is populated in `SILVER.PA_HOURLY`, with accepted results in `SILVER.PA_HOURLY_ACCEPTED`. |
| `fact_airnow_hourly` | Legacy ANALYTICS definition; live site × pollutant × UTC-hour data is populated in `SILVER.AIRNOW_HOURLY`, including revision/withdrawal status. |
| `dim_pollutant` | Observed parameter STRING; `LEAD` is never a parameter value. |
| `dim_date` | Calendar date; usable in UTC and Chicago date roles. |
| `dim_hour` | Unique UTC hour, plus UTC date/hour and Chicago date/hour/offset. Repeated fall DST 01:00 hours remain distinct. |
| `dim_site`, `dim_monitor`, `dim_sensor`, `dim_venue` | SCD2 natural key × supported effective instant, with stable hash surrogate, `row_hash`, half-open validity, and `is_current`. Typed common attributes plus the complete tracked attribute object. |
| `dimension_event` | Immutable dated source event; conflicting attributes at the same key/instant are rejected. |
| `warehouse_commit`, `warehouse_load_file` | Current loaded archive-year commit and its exact source file versions. |

Snowflake standard-table primary keys document the grain; they are not used
as an enforcement mechanism. The loader explicitly checks uniqueness,
commit lineage, and counts before committing. Facts use `TIMESTAMP_NTZ(6)`
with a documented UTC meaning and session `TIMEZONE=UTC`. Parquet logical
types are enabled, including UTC microsecond timestamps. Partition `year`
and `pollutant` are populated from the validated manifest paths as INT and
STRING; they are not inferred from Parquet payloads.

The EPA table records a date/pollutant clustering key. Automatic reclustering
remains suspended. `AQ_XS` is X-Small, auto-suspends after 60 seconds,
and has a 600-second statement timeout. Historical loading used the bounded
annual coordinator; live loading uses the separate hourly Cloud Run controller.
Neither path requires Snowpipe or a paid-account upgrade.

## Defensible dimension history

The initial site and monitor events use the exact immutable S07 ZIP
generations in [warehouse_references.json](../config/warehouse_references.json).
These are the same snapshots normalized into Cloud SQL, downloaded with
generation preconditions and verified SHA-256/byte/row counts. Reusing them
avoids requiring a new Cloud SQL administrator password or inventing history
from a current-row table. The reference record includes source URI/generation.

Both snapshots have extraction date **2026-06-26**. Initial metadata validity
starts on that date at 00:00 UTC, explicitly marked as day-precision snapshot
evidence, not the actual historical time of a move or method change. Earlier
facts resolve to surrogate **`'0'` (unknown)**. Source observation coordinates
and method codes remain available in the facts even when a dimension is
unknown. `First Year of Data` and `Last Sample Date` never become invented
monitor start/closure dates. Site activity dates are retained separately.

The caller prepares version tables from existing plus incoming source events.
`apply_dimension_events()` uses MERGE to insert new events/versions and close
changed intervals. Consecutive identical hashes create no extra dimension
version. Replay does not change existing rows. Conflicting same-instant
evidence aborts the load. Late documented events can split an interval;
surrogate keys are stable for unchanged boundaries. Facts are re-keyed within
the same transaction so their dimension version remains valid at observation
time. Unknown site/monitor counts are included in the load report.

`warehouse.check_history` runs the actual procedure in a disposable schema:
monitor move, method change, closure, unchanged snapshot, replay, earlier
unknown history, point-in-time lookup, DST offsets, and rollback. It removes
only its own randomly named test schema. Local Python tests also exercise
the history rules, but do not substitute for this Snowflake test.

## Exact loading and atomic publication

1. Read `_commits/2026.json` at a fixed generation. Validate its year, verified
   status, batch-specific file names, unique URIs, bytes, and source/pollutant
   row reconciliation. Never enumerate the curated data directory.
2. Hold a warehouse-wide loader lock plus the shared S12 year lock. S13, S12,
   cleanup, and future S14 dimension writers must respect these locks.
3. Verify every listed **live** object generation, size, and MD5. Snowflake
   external stages read live URLs, so merely finding an archived generation
   is insufficient.
4. COPY exactly `FILES=(...)` into a session-local raw table, in groups of at
   most 1,000 files. The 2026 plan contains one list of 50 files. `PURGE=FALSE`,
   `ON_ERROR=ABORT_STATEMENT`; no wildcard or `PATTERN` discovery is used.
5. Create typed staging and dimension version tables. Verify file coverage,
   identifiers/hour alignment, one monitor-hour key, and counts by pollutant.
6. Begin a transaction **after all DDL**. Apply dimension MERGEs, re-key facts,
   replace only the requested archive-year facts, and update commit/file
   ledgers. Verify warehouse counts and recheck all GCS versions before COMMIT.
   Any exception rolls back the promotion. Temporary staging is session-local.
7. Replay the same commit/reference digest: verify the fact counts and file
   ledger, return `unchanged`, and perform no second COPY or fact replacement.

If interrupted, inspect the process/query before releasing its exact GCS lock
generation. Never release a lock belonging to a live publisher or loader.
If the SQL COMMIT succeeded but a report write failed, rerunning verifies the
warehouse ledger and returns `unchanged` instead of duplicating rows.

## Step-by-step account handoff and execution

The following steps document account setup and reproduction. They were
completed on this machine on December 4; no further credential handoff is
needed for the verified 2026 load.

1. Sign in to the existing **trial** account. In a SQL worksheet run:

   ```sql
   SELECT CURRENT_ORGANIZATION_NAME() || '-' || CURRENT_ACCOUNT_NAME()
              AS ACCOUNT_IDENTIFIER,
          CURRENT_USER() AS USERNAME,
          CURRENT_ROLE() AS ROLE;
   ```

   Share only account identifier and username, or put them in the existing
   ignored `.env` file. Do not send a password, token, or private key to chat.
   Account details in Snowsight also supplies this identifier.

2. Set these local `.env` values (replace the first two placeholders):

   ```dotenv
   AIR_QUALITY_SNOWFLAKE_ACCOUNT=organization-account
   AIR_QUALITY_SNOWFLAKE_USER=your_username
   AIR_QUALITY_SNOWFLAKE_AUTHENTICATOR=externalbrowser
   AIR_QUALITY_SNOWFLAKE_ROLE=AQ_LOADER
   AIR_QUALITY_SNOWFLAKE_DATABASE=AIR_QUALITY
   AIR_QUALITY_SNOWFLAKE_SCHEMA=ANALYTICS
   AIR_QUALITY_SNOWFLAKE_WAREHOUSE=AQ_XS
   ```

   Keep password/token empty for browser authentication. When the connector
   opens the browser, complete login/MFA there. If the account does not support
   this browser authentication flow, configure an account-approved key-pair
   or programmatic token locally; do not weaken the account's MFA policy.

3. Bootstrap the schema/integration using ACCOUNTADMIN:

   ```sh
   .venv/bin/python -m pip install -e '.[dev,gcp,warehouse]'
   .venv/bin/python -m warehouse.load bootstrap
   ```

   It creates `AQ_LOADER`, grants it to the connected user, and prints the
   nonsecret `STORAGE_GCP_SERVICE_ACCOUNT`. Reviewed generated SQL is in
   `output/warehouse/aq-s12-2026-20261109221230/`. Existing integrations are
   not replaced, preserving their service identity.

4. Set `snowflake_storage_service_account` to that exact email in the ignored
   `infra/terraform.tfvars`. Then review and apply the Terraform plan:

   ```sh
   terraform -chdir=infra plan -out=s13.tfplan
   terraform -chdir=infra apply s13.tfplan
   ```

   Expected S13 changes: one custom read role and one bucket binding. It grants
   bucket metadata/listing and object reads under `curated/`, with no create,
   overwrite, delete, or purge permissions. Do not change the bucket identity
   or recreate existing resources. IAM propagation may require a retry.

5. Verify the connection and actual SCD2 procedure:

   ```sh
   .venv/bin/python -m warehouse.load check
   .venv/bin/python -m warehouse.check_history
   ```

6. Exercise one year, then repeat to verify idempotency:

   ```sh
   .venv/bin/python -m warehouse.load prepare --year 2026
   .venv/bin/python -m warehouse.load load --year 2026
   .venv/bin/python -m warehouse.load load --year 2026
   ```

   On an empty warehouse, expect first `loaded` with 6,988,009 rows and then
   `unchanged`; the completed project warehouse returns `unchanged` immediately.
   Inspect
   `load_result.json`, `replay.json`, and `history_check.json` before claiming
   S13 acceptance. `load_result.json` includes an uncached Chicago PM2.5 monthly
   query ID and elapsed time; the target is under ten seconds on X-Small.

## S14 handoff and acceptance limits

**December 5 architecture status:** live sources use the separate
`AIR_QUALITY.BRONZE` schema after raw GCS → PySpark/Dataproc preprocessing;
the hourly controller then updates `AIR_QUALITY.SILVER`. The
[S14 runbook](live_bronze.md) and [Silver methods](purpleair_methods.md) describe
their verified deployment. The ANALYTICS landing definitions below are the
earlier handoff contract and are not populated by the current live pipeline.

Legacy landing definitions are `landing_pa_reading`, `landing_pa_sensor_history`,
`landing_airnow_obs`, and `airnow_obs_history`. Current raw grain and revision
lineage are retained in BRONZE instead. Sensor and venue SCD2
tables include unknown members. S18 adds ten current planning assignments to
`DIM_VENUE` without inferring prior validity. See
[venue mapping and coverage](venue_mapping.md) for the source-specific fields
and the historical analysis join.
Cloud SQL `process_state` remains unchanged; the warehouse commit ledger is
the S13 load record.

`chicago_epa_hourly` covers the seven study counties. The monthly PM2.5 view
is sample-weighted, separates parameter and source unit basis, and excludes
negative, advisory-superseded, and non-hour-aligned measurements from its
mean while reporting their counts. It is an analytical query, not a
regulatory statistic or the final S19 scheduling analysis.

Sources: [Python 3.15 connector support](https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-install),
[account identifiers](https://docs.snowflake.com/en/user-guide/admin-account-identifier),
[GCS integration permissions](https://docs.snowflake.com/en/user-guide/data-load-gcs-config),
[COPY FILES and Parquet logical types](https://docs.snowflake.com/en/sql-reference/sql/copy-into-table),
[transaction boundaries](https://docs.snowflake.com/en/sql-reference/transactions),
[automatic clustering controls](https://docs.snowflake.com/en/user-guide/tables-auto-reclustering).

## Design choices a reviewer may ask about

**Why the star schema is not loaded from Cloud SQL.** Cloud SQL is the operational store for ingestion state. The warehouse loads the same immutable Cloud Storage objects that Cloud SQL catalogs, pinned by object generation, so every load is replayable and Cloud SQL stays out of the analytical path. Lineage is reconciled by file and row count (catalog, staged CSV, Parquet, Snowflake) rather than by copying tables across.

**Why all facts resolve to the unknown dimension member.** The AQS site and monitor listings are two snapshots from 2026-06-26. They say what a monitor is now, not when it moved or changed method, so earlier facts use the explicit unknown member `'0'` instead of an invented history. Each fact keeps its source coordinates and method code. Analyses that need a monitor's attributes join on `monitor_key` (and coordinates for park matching) in the fact table; the dimension begins to accumulate real versions only from the snapshot date forward. A way to link facts to the current dimension version through a Type-1 key was considered and not built.

**Why the clustering key is not maintained.** `fact_epa_hourly` declares `CLUSTER BY (TO_DATE(observed_hour_utc), pollutant)` and automatic reclustering is suspended. Data is loaded one archive year at a time, so micro-partitions are already ordered by time; the key records the intended access pattern and avoids reclustering cost on the trial account. We did not capture a partitions-scanned comparison to prove pruning.

