# EPA historical backfill

The December 4, 2026 live inventory verified all **233 staged CSVs**, covering
**907,024,502 catalog rows** and 218,661,382,349 bytes. Every listed object matched
its saved generation, MD5, byte count, CSV row count and raw-source lineage.
Before this backfill, Snowflake contained only the 6,988,009-row partial 2026
pilot. Evidence: `output/history/coverage_before.json`.

## Final acceptance — December 5, 2026

The complete frozen catalog is now loaded into Snowflake:

| Measure | Verified result |
| --- | ---: |
| Archive years | 37 (1990–2025 and partial 2026) |
| Catalog / staged / curated / warehouse rows | 907,024,502 each |
| Nonempty staged CSVs | 233 |
| Committed and loaded Parquet files | 2,012 |
| Committed Parquet bytes | 67,390,360,649 |
| Quarantined rows / removed duplicates | 0 / 0 |
| Duplicate monitor-hour keys / null keys / wrong lineage | 0 / 0 / 0 |
| Final uncached Chicago monthly query on XS | 2.508 seconds |
| Maximum annual monthly-query measurement | 3.308 seconds |

The national check compared all year/pollutant counts, matched every exact file
version and checked global monitor-hour uniqueness in disjoint UTC-year ranges.
There are no remaining catalog years or unexplained count discrepancies.
Measurement-level flags, including negative values and PM2.5 method advisories,
remain in the data. Sources: [final acceptance](../output/history/coverage_final.json),
[completed coordinator run](../output/history/latest_run.json),
[last annual load](../output/warehouse/aq-s12-1990-20261205220904/load_result.json).

The 37 currently published commits have an estimated **$7.592964** of Spark
compute plus shuffle usage. Including earlier pilot/diagnostic attempts brings
the recorded all-attempt estimate to **$7.7945**. These are usage-based estimates,
not the total bill; storage, transfer, Cloud Run, builds and Snowflake are
separate. See the [scale report](scale_report.md).

The final Snowflake table contains 43,599,047,680 compressed bytes, or
**40.605 GiB**, while retaining all reconciled rows. The source CSV, Parquet,
Snowflake table and scratch copies use different storage representations;
their byte counts must not be treated as equivalent independent data volumes.
The 2026 snapshot and historical dimension validity remain limited as described
below; full catalog coverage does not imply complete hourly coverage at every
monitor.

## Execution and capacity

Execution began with the complete 2025 archive (30,888,996 rows, seven files,
8,090,353,391 CSV bytes). Its baseline batch is `aq-s12-2025-20261204223512`.
The following command resumed that existing batch, publishing and loading only
after success:

```sh
.venv/bin/python -m spark.backfill_epa --years 2025 --workers 1 --executors 2 \
  --ttl-minutes 60 --execute
```

The baseline completed its transform in **1,462.789 seconds**, preserving all
30,888,996 rows with zero rejects and zero duplicate removals. The published
Parquet is 2,304,253,065 bytes. Measured DCU/shuffle usage gives estimates of
$0.296161 compute plus $0.027160 shuffle, or **$0.323321** combined. Snowflake
loaded all 65 committed Parquet files and reconciled every pollutant. Its replay
returned `unchanged`; the uncached Chicago monthly query took **0.610 seconds**.
The verified warehouse scope at that checkpoint contained **37,877,005 rows** across 2025 and
partial 2026. Evidence: `output/history/coverage_after_2025.json`, the Spark
commit and `output/warehouse/aq-s12-2025-20261204223512/`.

The optimized 2024 benchmark, `aq-s12-2024-20261204230745`, completed its Spark
transform/readback in **826.950 seconds** using three executors: 31,117,155 input
and output rows, no rejects, and 2,322,528,458 Parquet bytes. This is about 43%
less transform time than the similar-sized 2025 baseline. It changes both
resource count and execution layout, so the comparison does not isolate their
individual effects. Its warehouse load is verified: 31,117,155 rows from 65 files,
and the uncached Chicago monthly query took **0.755 seconds**. The verified
warehouse scope at this benchmark checkpoint is **68,994,160 rows** across
2024, 2025 and partial 2026. Later verified years appear in the running ledger.
Measured 2024 compute plus shuffle is **$0.248043**, about 23% below the baseline.
The comparison is saved in `output/history/benchmark_comparison.json`.

The first 2024 warehouse attempt hit the Connector 5.2 client query budget at
120 seconds during `COPY`; Snowflake confirmed the query was cancelled and no
2024 warehouse commit existed. The old `network_timeout` setting also limits
queries in Connector 5.x. The connection now sets `query_timeout=720` separately
from `request_timeout=120`, preserving the server's 600-second statement and
60-second queue limits. Recovery reuses the published Parquet without another
Spark run. Its retry completed `COPY` successfully in 122.029 seconds and passed
the full warehouse checks. See [Snowflake's timeout documentation](https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-connect#managing-connection-timeouts),
`output/history/2024_load_timeout_queries.json` and
`output/history/2024_copy_recovery_queries.json`.

The invocation above records the baseline's original code version. Current
code includes a different execution layout; recovery of that original batch
must use its saved request (`spark.cloud_epa resume/finalize`) rather than
submitting the year again with a new fingerprint.

`output/history/latest_run.json` and timestamped reports under
`output/history/runs/` record actual progress. They are mirrored to GCS under
`curated/epa_hourly/_backfill/`. A plan is not evidence that rows were processed.

The region's verified Dataproc limit is **30 DCUs**. The 2025 baseline uses two
executors plus the driver (about 12 DCUs). Subsequent historical jobs use three
executors plus the driver (about 16 DCUs), one year at a time, reserving 12 DCUs
for the hourly live normalizer: 28 DCUs combined. The runner checks regional quota
before starting, and fails before submission if requested concurrency would
consume that reserve. The saved quota snapshot is
`output/history/dataproc_quota.json`.

The full-priority project scope is 1990–2025, followed by the already loaded
partial 2026 snapshot. Both complete-year benchmarks reconcile. The remaining
1990–2023 run started on December 4 at 23:36 UTC and completed on December 5
at 22:22 UTC, processing 838,030,342 staged rows in 34 years, newest first.
Its wall time includes the local sleep interruption described below. All 34
years verified and no year failed. The command used was:

```sh
# Review the scope and conservative compute allowance without starting jobs.
.venv/bin/python -m spark.backfill_epa --years 1990-2023 --workers 1 --executors 3

# Execute the remaining scope after the two full-year benchmarks reconcile.
.venv/bin/python -m spark.backfill_epa --years 1990-2023 --workers 1 --executors 3 \
  --ttl-minutes 60 --execute
```

The November pilot and the 2025 baseline use the prior execution layout.
Subsequent jobs balance the uneven multiline-CSV partitions before caching and
cache exception results for counts, reason statistics and quarantine output.
These changes preserve normalization/QC semantics; each batch's code fingerprint
distinguishes its execution version. The actual readback/row reconciliation
still determines acceptance.

## Cost accounting

At the published us-central1 standard rate of $0.06/DCU-hour, a 12-DCU job with
a 60-minute TTL has an approximate $0.72 compute allowance; a 16-DCU job has
an approximate $0.96 allowance. The 2025 baseline plus 35 subsequent years
all reaching that TTL would be approximately $34.32 compute before
shuffle, GCS storage/operations, outbound transfer, Snowflake and retries.
This is a planning bound, not a billing cap or an account-balance statement.
The measured `approximateUsage` values in successful and failed attempts are
the basis for actual compute estimates. See
[Google Cloud Spark pricing](https://cloud.google.com/products/managed-service-for-apache-spark/pricing)
and [Cloud Storage pricing](https://cloud.google.com/storage/pricing).

The runner submits no new EPA downloads and spends no PurpleAir API points.
It uses the already verified staged CSVs, copies exact generations into scratch,
and retains the existing scratch lifecycle. Reported estimates do not treat
missing usage metrics or failed attempts as free.

## Publication and recovery

The submitter uses ADC and the Dataproc REST API, with a stable batch/request ID.
It saves the exact submission request locally and in GCS before POST, allowing
an uncertain submission to be queried and resumed without duplicating it.
The original interactive `gcloud` login is not needed.

The historical coordinator runs on the submitting computer. Submitted Spark
batches continue in GCP, but sleep can delay publication, warehouse loading and
submission of the next year. Keep that computer awake for the entire run; an
idle-sleep inhibitor does not prevent lid closure or explicit sleep. On December
5, the 1993 Spark batch succeeded at 08:57 UTC, while local sleep delayed its
warehouse completion until 21:38 UTC. The original coordinator then resumed
with 1992, without rerunning the successful Spark batch. Cloud-scheduled live
collection and Bronze/Silver processing continued independently. Treat this
interval as coordinator wall time, not Spark compute time. Do not start another
coordinator while the original process still owns the run lock.

Each year has a generation-protected lock. The coordinator also has a separate
lock, and serializes warehouse loads. A failed year stops new queued work;
already active years can finish. Only a confirmed terminal failed/cancelled
batch releases its normalization lock. Source checksums and input/output/reject/
duplicate reconciliation must pass before publishing an immutable commit.
Snowflake consumes the exact committed file list, then atomically promotes and
checks the fact rows and file ledger. Identical warehouse commits replay without
changing data. Historical fact keys are reassigned only when new site/monitor
reference events arrive; new facts always join to the valid dimension version.
This avoids repeatedly scanning all prior years for unchanged metadata. Real
Snowflake fixtures verify initial reassignment, unchanged references, late
historical evidence and transactional rollback.

For a saved ready request whose POST outcome is uncertain:

```sh
.venv/bin/python -m spark.cloud_epa resume --batch BATCH_ID \
  --project final-team-514205 --bucket final-team-514205-air-quality
```

Do not remove an active year or coordinator lock. Interrupted preparation or
an abandoned local coordinator requires confirmation of the original process
and cloud batch state before recovering the matching generation.

Regenerate the scale report from verified commits with
`.venv/bin/python -m spark.scale_report`. Catalog/staged, normalized and loaded
row counts remain separate. `year` means archive/local-standard year; UTC New
Year spillover remains with its source partition. Empty catalog cells do not
mean missing pipeline partitions. Historical dimension versions remain unknown
where the available site/monitor listing supplies no earlier effective dates.

The final national acceptance check passed after all years loaded. Reproduce it
with:

```sh
.venv/bin/python -m analysis.history_coverage --final \
  --output output/history/coverage_final.json
```

This requires every catalog year to be loaded, compares each source/commit/year/
pollutant count, checks the exact file ledger, scans for duplicate monitor-hour
keys across archive boundaries, and checks every fact's batch/generation lineage.
The same report includes Chicago month/pollutant coverage and exclusions.
