# Air Quality Planning for Outdoor Events

**ADSP 31011 final project, University of Chicago.** Team: Yujie Chen, Breanna Young, Bravo Nie, Tongyan Liu.

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.15-4B77A8?style=for-the-badge&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/Google%20Cloud-3B5CB8?style=for-the-badge&logo=googlecloud&logoColor=white" alt="Google Cloud">
  <img src="https://img.shields.io/badge/Cloud%20Run-4285F4?style=for-the-badge&logo=googlecloud&logoColor=white" alt="Cloud Run">
  <img src="https://img.shields.io/badge/PostgreSQL-3F6A91?style=for-the-badge&logo=postgresql&logoColor=white" alt="PostgreSQL">
  <img src="https://img.shields.io/badge/PySpark-3.5.3-9C4122?style=for-the-badge&logo=apachespark&logoColor=white" alt="PySpark">
  <img src="https://img.shields.io/badge/Snowflake-2E7490?style=for-the-badge&logo=snowflake&logoColor=white" alt="Snowflake">
  <img src="https://img.shields.io/badge/Terraform-5C3DA6?style=for-the-badge&logo=terraform&logoColor=white" alt="Terraform">
  <br>
  <img src="https://img.shields.io/badge/Docker-2F6AA5?style=for-the-badge&logo=docker&logoColor=white" alt="Docker">
  <img src="https://img.shields.io/badge/Streamlit-B53A3F?style=for-the-badge&logo=streamlit&logoColor=white" alt="Streamlit">
  <img src="https://img.shields.io/badge/Plotly-424E78?style=for-the-badge&logo=plotly&logoColor=white" alt="Plotly">
  <img src="https://img.shields.io/badge/Matplotlib-2F6A80?style=for-the-badge" alt="Matplotlib">
  <img src="https://img.shields.io/badge/Claude%20Desktop-98543A?style=for-the-badge&logo=claude&logoColor=white" alt="Claude Desktop">
  <img src="https://img.shields.io/badge/MCP-33333F?style=for-the-badge&logo=modelcontextprotocol&logoColor=white" alt="MCP">
  <img src="https://img.shields.io/badge/ChatGPT-10A37F?style=for-the-badge&logo=openai&logoColor=white" alt="ChatGPT">
  <br>
  <img src="https://img.shields.io/badge/pytest-0A9EDC?style=for-the-badge&logo=pytest&logoColor=white" alt="pytest">
  <img src="https://img.shields.io/badge/Ruff-D7FF64?style=for-the-badge&logo=ruff&logoColor=white" alt="Ruff">
  <img src="https://img.shields.io/badge/GitHub-24292F?style=for-the-badge&logo=github&logoColor=white" alt="GitHub">
  <img src="https://img.shields.io/badge/EPA%20AirData-1F6F4A?style=for-the-badge" alt="EPA AirData">
  <img src="https://img.shields.io/badge/AirNow-3B7A57?style=for-the-badge" alt="AirNow">
  <img src="https://img.shields.io/badge/PurpleAir-7B3FA0?style=for-the-badge" alt="PurpleAir">
</p>

A cloud data pipeline and two decision tools that help a Chicago-area outdoor fitness operator choose **which park** and **which class window** to use. The pipeline lands 37 archive years of EPA hourly air-quality records (907 million rows) and live PurpleAir and AirNow readings, normalizes them with PySpark, models them in Snowflake, and serves one read-only data contract to a Streamlit dashboard and a Claude Desktop MCP server.

**Final presentation:** [slides (PDF, 30 pages; 1–23 presented, 24–30 appendix)](docs/slides/ADSP31011_Air_Quality_Final.pdf).

**Jump to:** [Problem](#the-problem) · [Data](#data-sources) · [Architecture](#architecture) · [Results](#results) · [How to run](#how-to-run) · [Repository map](#repository-map) · [Docs](#documentation-index) · [Limitations](#limitations-and-operating-notes) · [Team](#team) · [Segment reference](#segment-reference-build-log)

<p align="center">
  <img src="docs/app/visit.png" alt="Chicago Air Planner, Plan a visit page" width="49%">
  <img src="docs/app/compare.png" alt="Chicago Air Planner, Compare places and times page" width="49%">
</p>

## The problem

The operator runs recurring outdoor classes in Chicago parks and needs two answers:

1. **Planning (historical).** Which park, and which window (morning 06:00–09:00 or afternoon 16:00–19:00, Chicago time), has had lower PM2.5 on the *same* dates?
2. **Day of class (live).** What are conditions near the parks right now, and which park is best for the next class?

No single source answers both. EPA AirData is authoritative and decades deep, but its monitors are sparse near the parks and the newest data is published with a lag. AirNow is current, but preliminary, with blank and withdrawn hours. PurpleAir sensors are dense and report every few minutes, but they read high (a raw bias of +5.17 µg/m³ against nearby AirNow stations in our Dec 7 validation) and need QC and an EPA correction before they can be compared with regulatory monitors.

This project builds the pipeline that makes the three sources comparable, then exposes the result two ways: the **Chicago Air Planner** dashboard (Streamlit) and a **Claude Desktop MCP server** for natural-language questions.

## Data sources

| Source | Used for | Scale | Access | Terms of use |
| --- | --- | --- | --- | --- |
| [EPA AirData hourly files](https://aqs.epa.gov/aqsweb/airdata/download_files.html) | Historical hourly concentrations for 8 parameter groups: ozone, SO₂, CO, NO₂, PM2.5 FRM/FEM, PM2.5 non-FRM/FEM, PM10, lead (1990–2026) | 296 year × group files, 233 non-empty: 907,024,502 rows, 6.26 GiB zipped, 218.7 GB as CSV | Public download | US federal government data published by EPA for public use. We cite EPA AQS as the source and do not commit the data files. |
| EPA AQS site and monitor listings | Monitor coordinates and metadata for matching parks and sensors to monitors | 20,994 sites, 370,090 monitors, 100 Chicago-area PM2.5 monitors | Public download | Same as above. |
| AirNow HourlyAQObs files | Recent hourly concentrations (preliminary) and the reference for validating the sensor correction; the last 72 hours are refetched every hour | 26 Chicago-area sites in the verified Nov 6–9 backfill | Public files, no API key needed | Preliminary, not fully validated. Under the [AirNow data use guidelines](https://docs.airnowapi.org/docs/DataUseGuidelines.pdf) we credit the EPA AirNow program, label the data as preliminary, and do not alter its values. It is a planning aid, not a basis for regulatory or public decisions; official figures come from EPA AQS. |
| PurpleAir API | Dense PM2.5 from a fixed 20-sensor cohort polled every 3 minutes, Dec 4, 2026 15:00 CST to Dec 10, 2026 00:00 CST | 26,903 distinct reports by Dec 7, 2026 15:53 CST | API key, kept in Secret Manager and never committed | Used under the [PurpleAir terms](https://www.purpleair.com/policies/terms-of-service) and [attribution rules](https://www.purpleair.com/attribution) for a non-commercial course project ("Data from PurpleAir"). PurpleAir's guidance limits publishing raw or derived data in public repositories, so the repository keeps only aggregates, QC counts and two small raw-response samples as pipeline evidence, never the full sensor history; those samples should be removed if PurpleAir asks. |

**Why a nationwide archive for a Chicago decision.** The park decision uses a Chicago slice (about 1.9 million monitor-hours at 46 PM2.5 monitor series). We load the whole nationwide archive for three reasons: it exercises the pipeline at the scale the course requires (907 M rows, 218.7 GB of CSV, too large for one machine), it lets the EDA place Chicago PM2.5 against the national distribution, and the same loaded history could serve another city without a new load.

The study covers ten approved parks; their coordinates, session windows and thresholds are in [`config/venues.yaml`](config/venues.yaml).

## Architecture

```mermaid
flowchart LR
    subgraph SRC["Data sources"]
        EPA["EPA AirData<br/>hourly ZIPs, 1990-2026"]
        AQS["EPA AQS<br/>site and monitor listings"]
        AN["AirNow<br/>HourlyAQObs, hourly"]
        PA["PurpleAir API<br/>20 sensors, every 3 min"]
    end

    subgraph GCP["Google Cloud (Terraform-managed)"]
        RUN["Cloud Run jobs<br/>+ Cloud Scheduler"]
        GCS[("Cloud Storage<br/>raw, staging, Parquet")]
        SQL[("Cloud SQL PostgreSQL<br/>operational state")]
        SPK["Dataproc Serverless<br/>PySpark"]
    end

    subgraph SNOW["Snowflake"]
        ANA["ANALYTICS<br/>star schema, EPA history"]
        BRZ["BRONZE then SILVER<br/>live PurpleAir and AirNow"]
        SRV["SERVING<br/>7 read-only views"]
    end

    subgraph USE["Use"]
        APP["Streamlit<br/>Chicago Air Planner"]
        MCP["Claude Desktop<br/>MCP server"]
    end

    EPA --> RUN
    AQS --> RUN
    AN --> RUN
    PA --> RUN
    RUN -->|"raw and staged files"| GCS
    RUN <-->|"run and file state"| SQL
    GCS -->|"batches"| SPK
    SPK -->|"curated Parquet"| GCS
    GCS -->|"COPY exact file lists"| ANA
    GCS -->|"live Parquet"| BRZ
    ANA --> SRV
    BRZ --> SRV
    SRV --> APP
    SRV --> MCP
```

A polished version of this diagram is slide 3 of the [final presentation (PDF)](docs/slides/ADSP31011_Air_Quality_Final.pdf).

### Data flow

1. **Historical (batch).** `ingestion.epa_manifest` catalogs every pollutant × year file. Cloud Run jobs download each ZIP to versioned `raw/epa/` objects and stage its CSV under `staging/epa/`, recording checksums and row counts in Cloud SQL. PySpark on Dataproc Serverless normalizes one archive year per batch into `curated/epa_hourly/year=YYYY/pollutant=CODE/` Parquet, and `warehouse.load` copies the exact committed files into the Snowflake `ANALYTICS` star schema.
2. **Live (incremental).** Cloud Scheduler runs the PurpleAir poller every 3 minutes and the AirNow collector at minute 40 UTC every hour. Each response is stored unchanged in GCS with a retrieval receipt. An hourly controller (minute 50 UTC) submits a bounded PySpark batch (at most 200 snapshots, 20-minute TTL), loads the Parquet into Snowflake `BRONZE`, and refreshes `SILVER`: QC-screened, EPA-corrected PurpleAir hours and AirNow hours with explicit revision and withdrawal status.
3. **Serving.** `warehouse.serving` publishes seven secure views in `AIR_QUALITY.SERVING`. The dashboard and the MCP server both read only those views, as the read-only `APP_READER` role on an X-Small warehouse.

### Tools and why we chose them

| Layer | Tool | Role | Why |
| --- | --- | --- | --- |
| Infrastructure | Terraform | GCS, Cloud SQL, Cloud Run jobs, Scheduler, Artifact Registry, IAM, secret containers, Spark networking, budget | Reproducible; `make infra-check` tests the configuration with a simulated provider |
| Ingestion | Python 3.15 on Cloud Run jobs + Cloud Scheduler | EPA download and staging, AQS listings, AirNow collector, PurpleAir poller | Serverless, scheduled, restartable; one image per job |
| Lake | Cloud Storage (versioned) | Immutable raw files, staged CSV, curated Parquet, commit ledgers | Object generations and checksums give exact lineage |
| Operational state (OLTP) | Cloud SQL for PostgreSQL | 11 normalized tables: ingest runs, files and versions; PurpleAir sensors, readings and poll log; AirNow observations and revisions; AQS sites and monitors | Constraints and transactions make ingestion state replay-safe |
| Processing | PySpark on Dataproc Serverless (custom Python 3.15 image) | Explicit schemas, UTC hour key, DST-safe local time, PM2.5 advisory flag, deduplication, Parquet by year and pollutant | 907 M rows and 218.7 GB of CSV are too large for a single node |
| Warehouse (OLAP) | Snowflake | `ANALYTICS` star schema with SCD2 dimensions, `BRONZE`/`SILVER` live layers, `SERVING` views | Columnar analytics; an X-Small warehouse that auto-suspends after 60 s fits the trial budget |
| Serving | Streamlit on Cloud Run (private) and a stdio MCP server | Six-page dashboard; seven tools (six typed plus a bounded `run_sql`) | Both use the same view contract, so answers agree |

### Design guarantees

- **Immutable, checksummed inputs.** Raw files are versioned GCS objects whose generations and checksums are recorded in Cloud SQL; a read-only reconciliation compares SQL, GCS and the catalog (zero mismatches across all 233 files).
- **Reconciliation at every hop.** Row counts agree by year and pollutant from catalog to staged CSV to Parquet to Snowflake (907,024,502 rows, no duplicate or null keys).
- **Replay-safe loads.** Snowflake loads use an explicit `COPY ... FILES` list, merge dimensions and replace facts by year in one transaction; replaying the same input returns `unchanged`.
- **Time handled once.** Each observation keeps its exact timestamp and a separate UTC-hour key; session windows are defined in Chicago time.
- **History kept.** `dim_site`, `dim_monitor`, `dim_sensor` and `dim_venue` are slowly changing (SCD2); where effective-date evidence is absent the key is the explicit unknown member `'0'`.
- **Quality is explicit.** PM2.5 advisory flags, AirNow blank, AQI-only and withdrawn status, and PurpleAir QC reasons are stored as columns instead of silently dropped rows.
- **Least privilege.** The apps read seven views as `APP_READER` with secondary roles disabled; MCP `run_sql` accepts one bounded SELECT against those views; Cloud Run reaches Snowflake with workload identity federation, so no password or key ships in an image.
- **Cost control.** Free-trial credits only, a $50/month project budget with alerts at 50, 90 and 100 %, and a Snowflake warehouse that suspends after 60 s with a 600 s statement timeout.

## Results

**Status as of Dec 7, 2026** (the day of the presentation recording). The live feeds are running: the PurpleAir poller (every 3 minutes), the AirNow collector (hourly) and the hourly controller were all enabled and completed on schedule over the previous 48 hours. The live-data figures below come from a snapshot read at **Dec 7, 2026 15:53 CST**; the campaign continues until Dec 10, 2026 00:00 CST, so live counts keep growing after the recording. The historical EPA results do not change.

### Pipeline scale and reliability

| Measure | Result | Evidence |
| --- | --- | --- |
| EPA archive loaded | **907,024,502 rows**, 37 archive years (2026 is partial), from 233 non-empty ZIPs. Counts agree at every hop: catalog, staged CSV, Parquet and Snowflake; 0 duplicate or null keys | [Scale report](docs/scale_report.md), [final reconciliation](output/history/coverage_final.json) |
| Distributed processing | 218.7 GB of CSV became 67.4 GB of Parquet in 2,012 files. The 37 yearly batches took 25,599.8 s of transform time (7.1 h, 115.9 DCU-hours) for an estimated $7.59 of compute and shuffle | [Scale report](docs/scale_report.md), [`output/spark/`](output/spark/) |
| Tuning | A full-year batch ran 43 % faster (1,462.8 s to 827.0 s) after moving from two to three executors and changing the layout | [Benchmark](output/history/benchmark_comparison.json) |
| Warehouse | 40.6 GiB compressed in Snowflake; an uncached Chicago monthly PM2.5 query takes 2.5 s on an X-Small warehouse; the 21 serving-view check queries took at most 2.47 s | [Warehouse model](docs/warehouse_model.md), [serving views](docs/serving_views.md) |
| Live ingestion | One hourly batch of 200 snapshots loaded 3,126,744 Bronze records in 796.69 s; replaying it returned `unchanged` | [Live Bronze runbook](docs/live_bronze.md) |
| Tests | 266 passed, 4 opt-in PostgreSQL tests skipped (re-run Dec 7, 2026) | [`tests/`](tests/) |

### What the data says (historical, five primary parks)

| Question | Finding | Evidence |
| --- | --- | --- |
| Morning or afternoon? | On 411 shared dates (Feb 1, 2025 to Apr 30, 2026), the 16:00–19:00 window averaged 1.00–1.59 µg/m³ below 06:00–09:00 at each of four distinct EPA monitors; the afternoon was lower on 54–60 % of dates | [Findings](docs/analysis_findings.md) |
| Which park? | Marquette Park had the lowest mean: 8.28 µg/m³ in the afternoon window. Garfield and Douglass Parks share one monitor and are counted once | [Findings](docs/analysis_findings.md) |
| Bad-air episodes | 121 runs of consecutive hours above 35 µg/m³ across the four monitor series (longest 36 h); independent Snowflake SQL reproduced every start, end, duration and peak | [Findings](docs/analysis_findings.md), [verification](output/scheduling/primary/episode_verification.json) |
| How often a class hour is elevated | Summed over the four monitor series, 92 of 4,924 morning session hours (1.87 %) and 50 of 4,928 afternoon session hours (1.01 %) exceeded 35 µg/m³; shared monitor counted once. As an illustration only: a class that meets three times a week for three hours (about 470 hours a year) would expect roughly 8.8 elevated hours in the morning window against 4.7 in the afternoon, about 4 fewer a year | [`distributions.csv`](output/scheduling/primary/distributions.csv), [findings](docs/analysis_findings.md) |
| How certain the afternoon gap is | Each monitor series has a 95 % block-bootstrap interval that excludes zero (for example Portage −1.48 to −0.50 µg/m³); the Wilcoxon test is below 0.05 for all four, the sign test for three of four. The median gap is smaller than the mean, so for one class the live check matters more than the schedule | [Findings](docs/analysis_findings.md#how-certain-is-the-afternoon-advantage) |
| Coverage | Ten approved parks: five with an EPA PM2.5 monitor within 5 km (primary), four within 10 km (exploratory). Jackson Park is unassigned; its nearest eligible monitor is 10.84 km away | [Venue mapping](docs/venue_mapping.md) |

### Live data and sensor correction (snapshot Dec 7, 2026 15:53 CST)

| Measure | Result | Evidence |
| --- | --- | --- |
| PurpleAir campaign | 20 of 20 sensors reporting, 26,903 distinct reports, 99.1 % usable; 1,324 of 1,440 closed sensor-hour slots pass QC | [Final EDA](docs/eda_final.md) |
| AirNow PM2.5 | 52.9 % of station-hours carry a usable concentration; the rest are blank, AQI-only or withdrawn | [Final EDA](docs/eda_final.md) |
| EPA correction | Against nearby AirNow PM2.5 (733 reference-hours at 11 stations over the Dec 5–7 holdout), mean absolute error fell from 5.51 to 1.54 µg/m³ and bias from +5.17 to +0.10; MAE fell for 19 of 20 sensors. The raw bias was larger in the first Dec 5 check (+7.65 over 259 reference-hours, MAE 7.67 to 1.41), so the size of the sensor bias depends on the period and weather. The earlier frozen validation (226 reference-hours) gives 7.69 to 1.42 | [Final EDA](docs/eda_final.md), [calibration report](docs/calibration_report.md) |

## How to run

### Prerequisites

| Need | For |
| --- | --- |
| Python 3.15 (`>=3.15,<3.16`) | Everything |
| Java 17 | Local PySpark tests only (they skip with a reason if Java 17 is missing) |
| Docker | Optional disposable PostgreSQL for the opt-in integration tests |
| Terraform 1.7+, `gcloud`, a Google Cloud trial project, a Snowflake trial account, a PurpleAir API key | Deploying the cloud pipeline only |

### A. Reproduce locally (no cloud account, no credentials)

From the repository root:

```sh
python3.15 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev,analysis,app,spark,warehouse,epa]'
make test
```

`make test` takes about 30 seconds and should report 266 passed and 4 skipped. The skipped tests are opt-in PostgreSQL integration tests (see [`docs/cloudsql.md`](docs/cloudsql.md)).

The retained snapshots under `output/` let you rebuild the analyses offline. The first three commands overwrite their committed report and figures (on a clean copy the content came out identical); the last writes a replay to `tmp/` that matches `output/epa/manifest.csv`:

| Command | Reproduces | Writes |
| --- | --- | --- |
| `python -m analysis.calibration` | PurpleAir correction check against AirNow | [`docs/calibration_report.md`](docs/calibration_report.md), `output/calibration/` |
| `python -m analysis.scheduling` | Five-park morning vs afternoon study | [`docs/analysis_findings.md`](docs/analysis_findings.md), `output/scheduling/primary/` |
| `python -m analysis.eda.study --snapshot output/eda/dec07/snapshot.json.gz` | Final exploratory analysis | [`docs/eda_final.md`](docs/eda_final.md), `output/eda/dec07/` |
| `python -m ingestion.epa_manifest --catalog-file output/epa/catalog.html --output-dir tmp/epa-replay` | EPA catalog manifest (296 cells) | `tmp/epa-replay/` |

The notebooks [`analysis/eda/final_eda.ipynb`](analysis/eda/final_eda.ipynb) and [`analysis/scheduling.ipynb`](analysis/scheduling.ipynb) present the same results interactively. To open them, install Jupyter separately; it is not one of the project extras.

### B. Deploy the cloud pipeline

This needs your own Google Cloud trial project and Snowflake trial account. Each step names the runbook with exact commands, expected output and recovery steps.

| Step | What to run | Runbook |
| --- | --- | --- |
| 1. Configure | `cp infra/terraform.tfvars.example infra/terraform.tfvars` and fill in your project and billing IDs; `cp .env.example .env` and fill in only what a step needs. Both files are git-ignored | [`docs/infra.md`](docs/infra.md) |
| 2. Provision Google Cloud | `terraform -chdir=infra init`, `make infra-check`, `terraform -chdir=infra plan -out=plan.tfplan`, then `terraform -chdir=infra apply plan.tfplan`; `make infra-smoke` runs billable cloud checks | [`docs/infra.md`](docs/infra.md) |
| 3. Create the operational schema | `python -m ingestion.db migrate`, then `grant-workers` and `check` | [`docs/cloudsql.md`](docs/cloudsql.md) |
| 4. Land the EPA archive | `python -m ingestion.epa_manifest`, then `ingestion.epa_download` and `ingestion.epa_stage` (Cloud Run jobs; each supports `--dry-run` and `--verify-only`), and `ingestion.aqs_listings` | [Manifest](docs/epa_manifest.md), [download](docs/epa_download.md), [staging](docs/epa_stage.md), [AQS](docs/aqs_listings.md) |
| 5. Normalize with PySpark | One year: `python -m spark.cloud_epa plan --year 2026`, then `submit` and `finalize`. All years: `python -m spark.backfill_epa --years 1990-2025` (a dry plan; add `--execute` to start billable batches) | [Spark runbook](docs/spark_normalization.md), [backfill](docs/epa_backfill.md) |
| 6. Load the Snowflake history | `python -m warehouse.load prepare --year 2026`, then `bootstrap`, `check` and `load` (loads are idempotent) | [Warehouse model](docs/warehouse_model.md) |
| 7. Start live collection | Cloud Scheduler triggers the `aq-airnow-collect` job (hourly, minute 40 UTC) and the `aq-purpleair-poll` job (every 3 minutes); the hourly controller (`warehouse.live_pipeline`) submits the Spark batch, loads Bronze and refreshes Silver. Manual runs: `python -m spark.cloud_live plan`, `submit`, `finalize`; `python -m warehouse.live prepare`, `bootstrap`, `load`, `sync` | [AirNow](docs/airnow_collect.md), [PurpleAir](docs/purpleair_poll.md), [campaign](docs/collection_campaign.md), [Live Bronze](docs/live_bronze.md) |
| 8. Publish the serving views | `python -m warehouse.serving --deploy`, then `python -m warehouse.serving` to verify under `APP_READER` | [Serving views](docs/serving_views.md) |
| 9. Run the apps | See C | [Dashboard](docs/app/README.md), [MCP](docs/mcp.md) |

### C. Run the dashboard and the Claude Desktop server

Both read the seven `SERVING` views with the read-only `APP_READER` role, so they need Snowflake access from step 8 (see [Configuration and secrets](#configuration-and-secrets)). Without access, the screenshots in [`docs/app/`](docs/app/README.md) show the main dashboard pages.

```sh
# Streamlit dashboard at http://localhost:8501
python -m pip install -e '.[app]'
python -m streamlit run app/dashboard.py

# Claude Desktop MCP server: adds "chicago-air-planner", then fully quit and reopen Claude Desktop
python -m pip install -e '.[mcp]'
python mcp/configure_claude.py --install
python mcp/smoke.py
```

The deployed dashboard is a private Cloud Run service (`aq-streamlit`); [`docs/app/README.md`](docs/app/README.md) shows how to open it through `gcloud run services proxy`. Questions to try in Claude Desktop (more in [`docs/mcp.md`](docs/mcp.md)):

- *Compare morning and afternoon PM2.5 at Portage and Marquette across all shared dates.* (411 dates; Portage 10.16 to 9.16, Marquette 9.33 to 8.28 µg/m³)
- *Why is Jackson Park missing from the historical comparison?*
- *Which park currently has the best air condition?*
- *Which park should I visit tomorrow afternoon?*

### Configuration and secrets

- [`.env.example`](.env.example) lists variable names only: project and bucket, Cloud SQL, PurpleAir read key, and Snowflake connection settings. Copy it to `.env` for local runs that need cloud access. Non-secret defaults live in [`config/settings.yaml`](config/settings.yaml).
- Real values are never committed. `.env`, `*.tfvars`, `*.tfplan` and `*.tfstate` are git-ignored. Cloud Run jobs read secrets from Secret Manager (Terraform creates only the empty containers), and the deployed dashboard uses workload identity federation instead of a stored credential.

## Repository map

| Path | Contents |
| --- | --- |
| `infra/` | Terraform for the Google Cloud resources, with simulated-provider tests in `infra/tests/` |
| `ingestion/` | EPA manifest, download and staging; AQS listings; AirNow collector; PurpleAir poller; migration runner; job Dockerfiles and Cloud Build files |
| `cloudsql/` | `migrations/` (operational PostgreSQL schema) and `compose.yaml` (disposable local test database) |
| `spark/` | PySpark normalization (`normalize_epa.py`, `normalize_live.py`), explicit schemas, and Dataproc batch orchestration (`cloud_epa.py`, `cloud_live.py`, `backfill_epa.py`) |
| `warehouse/` | Snowflake loaders and checks (`load.py`, `live.py`, `serving.py`), SCD2 logic, Silver SQL and the MCP SQL guard |
| `snowflake/` | `ddl/` (bootstrap, star schema, live Bronze) and `views/` (Chicago and serving views) |
| `analysis/` | Calibration, venue mapping, scheduling study, EDA (`eda/`), quality profiling, and the notebooks |
| `app/` | Streamlit "Chicago Air Planner": `dashboard.py`, question routing, charts, and the Cloud Run Dockerfile |
| `mcp/` | Claude Desktop MCP server (`server.py`), installer (`configure_claude.py`) and protocol smoke test |
| `config/` | Non-secret settings, venue list, calibration and collection-strategy parameters |
| `docs/` | Runbooks, evidence reports and data contracts; `docs/app/` holds dashboard screenshots |
| `output/` | Retained evidence (JSON, CSV, figures) and the snapshots used for offline replay |
| `tests/` | pytest suite with deterministic fixtures in `tests/fixtures/` |
| `plan/` | Segment plan and dependency order ([`PROJECT_SEGMENTS.md`](plan/PROJECT_SEGMENTS.md)) |
| `other/` | The original project proposal |
| `Makefile` | `make lint` (ruff), `make test` (pytest), `make infra-check` (Terraform tests), `make infra-smoke` (billable cloud verification) |

## Documentation index

- **Presentation:** [final slides, PDF](docs/slides/ADSP31011_Air_Quality_Final.pdf), exported from PowerPoint with live numbers as of Dec 7, 2026.
- **Design and contracts:** [data contracts](docs/data_contracts.md), [warehouse model](docs/warehouse_model.md), [serving views](docs/serving_views.md), [live Bronze and Silver](docs/live_bronze.md), [venue mapping](docs/venue_mapping.md), [PurpleAir methods](docs/purpleair_methods.md).
- **Runbooks:** [infrastructure](docs/infra.md), [Cloud SQL](docs/cloudsql.md), [EPA manifest](docs/epa_manifest.md), [EPA download](docs/epa_download.md), [EPA staging](docs/epa_stage.md), [AQS listings](docs/aqs_listings.md), [AirNow collector](docs/airnow_collect.md), [PurpleAir poller](docs/purpleair_poll.md), [Spark normalization](docs/spark_normalization.md), [historical backfill](docs/epa_backfill.md), [collection campaign](docs/collection_campaign.md), [dashboard](docs/app/README.md), [Claude Desktop MCP](docs/mcp.md).
- **Evidence and findings:** [scale report](docs/scale_report.md), [data quality](docs/dq_report.md), [final EDA](docs/eda_final.md), [initial source findings](docs/eda_findings.md), [scheduling findings](docs/analysis_findings.md) (earlier [two-park report](docs/analysis_findings_portage_humboldt.md)), [calibration report](docs/calibration_report.md), [PurpleAir feasibility](docs/purpleair_feasibility.md), [collection review](docs/collection_review.md).

## Limitations and operating notes

- **Why Snowflake does not read from Cloud SQL.** Cloud SQL is the operational (OLTP) store: it holds ingest runs, file versions and checksums, PurpleAir and AirNow state, and the AQS site and monitor tables. The Snowflake star schema is built from the same immutable files in Cloud Storage that Cloud SQL catalogs, not from an export of Cloud SQL, so a load can be replayed from exact object generations and does not need a Cloud SQL administrator credential. The cost is that the two stores are reconciled by file lineage and row counts rather than by a table-to-table copy ([warehouse model](docs/warehouse_model.md)).
- **Why every fact points at an "unknown" dimension version.** The AQS listings are single snapshots dated 2026-06-26 with no evidence of when a monitor moved or changed method, so we do not invent history: facts resolve to the explicit unknown member `'0'`, and each fact keeps its own coordinates and method code. The scheduling queries therefore join facts to monitors by key and coordinates, not through `dim_monitor`. SCD2 is implemented and used going forward from the snapshot date, but the historical dimension is effectively one version.
- **Planning recommendations rest on few dates.** "Plan ahead" ranks the historical means for the same season and day type, so a winter weekend can rest on about 30 shared dates and a difference of a few tenths of a µg/m³. The card shows the number of comparable dates, but not an interval; treat small gaps as ties.
- **"Go now" compares only parks with a fresh reading.** The live page ranks parks that have a fresh reading from at least two independent monitors, so it can compare far fewer than ten parks; the others have no qualifying sensor or a stale reading. The coverage view lists the gaps.

- **PM2.5 only for the park decision.** Other pollutants are ingested and reconciled but are not used by the planner. "Elevated" means an hourly PM2.5 above 35 µg/m³ (the threshold in [`config/venues.yaml`](config/venues.yaml)); this is a planning aid, not health advice.
- **Small differences, short window.** The afternoon advantage is about 1–1.6 µg/m³ on average over 411 shared dates and holds on 54–60 % of them, so it is a tendency, not a guarantee for a given day. Park values describe the nearest EPA monitor (distances in the [findings](docs/analysis_findings.md)), not the park itself.
- **Sensor correction is validated lightly.** The check compares PurpleAir with nearby preliminary AirNow stations over the first campaign hours. It is not a collocation study, and no local model is fitted.
- **Live sources are preliminary and still filling.** AirNow values can change or be withdrawn, and the PurpleAir campaign ends Dec 10, 2026 00:00 CST. The latest EPA archive period precedes the live campaign, and the 2026 EPA year is partial (catalog dated June 25, 2026).
- **Trial infrastructure.** The Google Cloud trial credits expire on Jan 6, 2027 ([`docs/infra.md`](docs/infra.md)), so the live deployment should not be relied on after that date. The retained snapshots under `output/` keep the analysis reproducible without it.

## Team

Yujie Chen, Breanna Young, Bravo Nie and Tongyan Liu.

We had no fixed split of responsibilities. The four of us met together for each piece of work, discussed the design and decisions as a group, and built it in those sessions, so every stage of the pipeline, the analysis, the dashboard, the MCP server and the presentation reflects shared input from the whole team. The segment numbers (S01 to S25) in this repository are a work breakdown that we used to scope and sequence the build, not an assignment of individuals to segments. Scope and the dependency order are in [`plan/PROJECT_SEGMENTS.md`](plan/PROJECT_SEGMENTS.md).

---

## Segment reference (build log)

The sections below are the per-segment build log, kept for reference: setup commands, evidence and handoff notes as each piece was delivered. Counts in them were recorded when that segment was verified; the [Results](#results) section and the linked reports hold the final figures.

Each segment's install line lists the extras that segment's code needs. To run
the whole test suite, install the extras listed under
[A. Reproduce locally](#a-reproduce-locally-no-cloud-account-no-credentials).

### S01: scaffold and contracts

The shared schemas, keys, time rules, source mappings, and GCS object layout are
in [`docs/data_contracts.md`](docs/data_contracts.md). Non-secret defaults live
in [`config/settings.yaml`](config/settings.yaml). Copy `.env.example` to `.env`
for local development and fill values only when a later segment needs them.
Do not commit `.env` or credentials.

Use Python 3.15. Set up the development tools and run the checks:

```sh
python3.15 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev,analysis,app,spark,warehouse,epa]'
make test
```

Measurement files are not checked into this repository. S03 retains a small
public catalog snapshot and its manifest for reproducibility. EPA AirData comes
from its public [download catalog](https://aqs.epa.gov/aqsweb/airdata/download_files.html);
live sources and access requirements are recorded in the contracts. Each
owner's sign-off is tracked in the review table at the end of that document.
Changes to keys, grains, or units should be recorded there before dependent
segments implement them.

### S02: Google Cloud infrastructure

`infra/` contains Terraform for versioned GCS, Cloud SQL, job identities,
secret containers, Artifact Registry, paused Run job schedules, Spark networking,
and a project budget. See [`docs/infra.md`](docs/infra.md) for resource names,
cost assumptions, trial requirements, deployment, and cloud verification.

```sh
terraform -chdir=infra init -backend=false
make infra-check
```

These tests use a simulated Google provider and do not provision resources.
S02 is deployed in `final-team-514205`: the final real plan reports no changes,
all five placeholder jobs passed, and the cloud Spark Parquet check passed.
That S02 snapshot predates the enabled PurpleAir and AirNow collectors;
only live-sync remains paused in the November 9 validation. See
[`docs/infra_evidence.json`](docs/infra_evidence.json) for recorded cloud results.
`make infra-smoke` requires authentication and runs billable verification jobs
against the confirmed trial project.
It now requires `AIR_QUALITY_SPARK_IMAGE` to identify a digest-pinned
Python 3.15 Spark image; see [Spark setup](docs/spark_normalization.md).

### S03: EPA AirData manifest

`ingestion/epa_manifest.py` reads the hourly catalog and emits every configured
pollutant × year cell from 1990 through the latest catalog year, preserving
empty files and marking absent entries as `missing`. It prints row/size totals
and saves the HTML, source metadata, CSV, and per-pollutant JSON summary.

```sh
python -m ingestion.epa_manifest
# Reproduce the saved snapshot without network access:
python -m ingestion.epa_manifest --catalog-file output/epa/catalog.html \
  --output-dir tmp/epa-replay
```

The completed snapshot covers **296 cells (1990–2026): 233 nonempty, 63 empty,
0 missing**, totaling **907,024,502 listed rows** and **6.26 GiB** of estimated
compressed ZIP bytes. The catalog entries are dated June 25, 2026; latest-year
counts are partial. The scraper downloads only the catalog. See
[`output/epa/manifest.csv`](output/epa/manifest.csv),
[`output/epa/summary.json`](output/epa/summary.json), and
[`docs/epa_manifest.md`](docs/epa_manifest.md) for provenance, empty-file flags,
validation, and the S06 handoff. `make test` includes the saved-fixture tests.

### S05: Cloud SQL operational schema

`cloudsql/migrations/001_operational.sql` defines ingestion state, PurpleAir
sensor and poll data, AirNow current observations and revisions, and AQS site
and monitor listings. `ingestion/db.py` applies numbered SQL migrations in a
transaction, checks their hashes on rerun, and connects either to local
PostgreSQL or Cloud SQL through the Python connector. The migration and local
integration instructions are in [`docs/cloudsql.md`](docs/cloudsql.md).

```sh
docker compose -f cloudsql/compose.yaml up -d --wait
# Export the loopback test-database DSN from docs/cloudsql.md as
# AIR_QUALITY_CLOUDSQL_DSN, then:
python -m ingestion.db migrate
export AIR_QUALITY_TEST_POSTGRES_DSN="$AIR_QUALITY_CLOUDSQL_DSN"
make test
```

The compose password is for the disposable loopback-only test database. Cloud
SQL requires an administrator connection for the first migration and SQL
grants; the S02 IAM roles alone do not have table privileges.

### S06: EPA ZIP downloader

`ingestion/epa_download.py` streams nonempty EPA ZIPs into versioned
`raw/epa/{year}/{file}.zip` objects, verifies their checksums and actual sizes,
and records current and historical generations in Cloud SQL. Empty entries
are recorded as skipped. It supports bounded concurrency, retries, selective
reruns, and a read-only SQL/GCS reconciliation command.

The full manifest is landed: **233 ZIPs (6.26 GiB), 63 empty entries skipped**.
The deployed Python 3.15 job's full rerun reused all 233 files without errors
or new generations. Final SQL/GCS reconciliation found **zero mismatches**.

```sh
python -m pip install -e '.[dev,epa]'
python -m ingestion.epa_download --dry-run
# With the GCS/project and Cloud SQL connection environment configured:
python -m ingestion.epa_download --years 2026 --pollutants carbon_monoxide,pm25_non_frm_fem,lead
python -m ingestion.epa_download --verify-only
```

The Cloud Run image uses `ingestion/Dockerfile.epa`; deployment, verification,
and S10 handoff details are in [`docs/epa_download.md`](docs/epa_download.md).

### S10: EPA CSV staging

`ingestion/epa_stage.py` validates each downloaded EPA ZIP at its recorded GCS
generation, streams its CSV member into `staging/epa/{param}/{year}/`, and
records the verified CSV row count in Cloud SQL. Staged object names include
the raw generation, so a source replacement cannot be confused with its
previous CSV. A read-only check compares SQL, GCS metadata, and manifest row
counts; differences are listed by pollutant and year.

The deployed job has staged **233/233 files**: **907,024,502 rows** and
**218,661,382,349 CSV bytes**. A full rerun reported 233 unchanged objects;
the final SQL/GCS/catalog verification found zero mismatches.

```sh
python -m ingestion.epa_stage --dry-run
# With the GCS/project and Cloud SQL connection environment configured:
python -m ingestion.epa_stage --years 2026 --pollutants carbon_monoxide
python -m ingestion.epa_stage --verify-only
```

Deployment, commands, and full-run evidence are in
[`docs/epa_stage.md`](docs/epa_stage.md).

### S07: AQS site and monitor listings

`ingestion/aqs_listings.py` validates the published site and monitor ZIPs,
uploads immutable SHA-256-named copies to GCS, and upserts their rows into
Cloud SQL after migration 002. It prints the Chicago-area PM2.5 monitor list
and writes [`output/aqs/chicago_pm25_monitors.csv`](output/aqs/chicago_pm25_monitors.csv).
See [`docs/aqs_listings.md`](docs/aqs_listings.md) for source counts,
reproduction, and the Cloud SQL load evidence.

### S09: AirNow hourly collector

`ingestion/airnow_collect.py` refetches the preceding 72 completed UTC hours,
archives immutable public HourlyAQObs files, and upserts Chicago-area
concentrations and AQI into Cloud SQL. All observations are preliminary;
changed or withdrawn values retain their prior versions.

The verified backfill contains **2,359 observations across 26 sites and 72
hours**, from November 6, 2026 at 07:00 through November 9 at 06:00 UTC.
The identical-window rerun inserted **zero rows** and reused all **72 raw
snapshots**. SQL-to-source reconciliation found **zero mismatches**. There
were zero live revisions in these runs; revision behavior passed the isolated
PostgreSQL integration test.

```sh
python -m pip install -e '.[dev,airnow]'
gcloud run jobs execute aq-airnow-collect \
  --project=final-team-514205 --region=us-central1 --wait
# With the standard Cloud SQL/GCS connection environment configured:
python -m ingestion.airnow_verify --end-hour 2026-11-09T06:00:00Z \
  --hours 72 --report output/airnow/verification.json
```

The hourly scheduler runs at minute 40 UTC. See
[`docs/airnow_collect.md`](docs/airnow_collect.md) for configuration, recovery,
pausing, source semantics, and S14/S17 handoff details.

### S11/S12: EPA normalization and cloud scale

`spark/normalize_epa.py` implements explicit schemas, UTC parsing, Chicago DST
display fields, pollutant unit conversion, PM2.5 advisory preference, and
deterministic monitor-hour revision deduplication. Exceptions retain source
lineage and reasons; null and negative concentrations remain visible.

All project execution uses **Python 3.15**, including the custom Dataproc
image. Local Spark also needs Java 17:

```sh
.venv/bin/python -m pip install -e '.[dev,spark,gcp]'
# Set JAVA_HOME to Java 17, then (the full suite needs the extras in How to run):
make test
.venv/bin/python -m spark.cloud_epa plan --year 2026
```

The latest verification (December 7, 2026) passed **266 tests**, with four
opt-in database tests skipped. Coverage includes actual local Spark execution, lead partition
typing, Parquet round trips, manifest isolation, rollback, backfill recovery,
connection timeout budgets and cleanup safety. Without a usable Java 17 runtime,
JVM tests skip with a reason. Current processing scope, actual rows/bytes, runtime,
and compute estimates are in [the scale report](docs/scale_report.md).

The **2026 pilot is published and verified**: 6,988,009 input/output rows,
zero rejected or removed rows, and 514,136,327 Parquet bytes across 50 files.
Cloud execution used Python **3.15.2** and Spark **3.5.3**. It preserved 3,579
valid samples beginning at `:26`, with exact sampling timestamps, a separate
UTC-hour key, and an alignment flag. The full frozen 1990–2026 catalog is now
processed and loaded: **907,024,502 rows**, **233 staged CSVs**, and **2,012
committed Parquet files** totaling 67,390,360,649 bytes. All 37 archive years
reconcile, with no quarantined or deduplicated rows. Measurement-level quality
flags remain available. The 2026 snapshot is a partial year. See the
[final national acceptance](output/history/coverage_final.json) and
[historical runbook](docs/epa_backfill.md).

[The runbook](docs/spark_normalization.md) provides step-by-step setup,
submission, publication, replay, and recovery. S13 must load exact committed
file lists, and `year` partitions use the EPA archive/local-standard year.

### S13: Snowflake warehouse and live data

**Live-data architecture update:** PurpleAir and AirNow now have a separate
raw GCS → Dataproc/PySpark → Parquet → Snowflake `BRONZE` implementation.
It preserves source observations and revision snapshots. The downstream
incremental `SILVER` tables now apply QC, hourly aggregation, correction and
AirNow revision/withdrawal handling. See the [S14 runbook](docs/live_bronze.md) for
commands, credential setup, replay guarantees and deployment evidence.

The hourly controller is enabled at **minute 50 UTC**, following AirNow's
minute-40 collector; PurpleAir polls every three minutes. The cloud preflight
recovered a failed preparation. The subsequent Scheduler-triggered batch
processed **200 snapshots and loaded 3,126,744 Bronze records**, bringing the
verified total to **3,284,199 unique records** at that deployment checkpoint.
Replay returned `unchanged`. Current data has priority over the remaining
archive backlog. Subsequent Bronze/Silver counts and quality results are in
[the current quality report](docs/dq_report.md); the December 4 Silver cloud
preflight and deterministic production replay both passed.

Snowflake ANALYTICS contains **907,024,502 verified EPA rows** across 1990–2025
and partial 2026. The December 5 national acceptance matched every year/pollutant
count and all 2,012 file versions, with zero duplicate monitor-hour keys, null
keys or incorrect fact lineage. The final uncached Chicago monthly-average
query took **2.508 seconds** on `AQ_XS`; every annual measurement stayed below
10 seconds. Benchmark replay returned `unchanged`, and actual SCD2/history
fixtures passed. Historical site and monitor dimension keys remain unknown
where effective-date evidence is absent; source identifiers and observation
attributes are retained. The [completed run ledger](output/history/latest_run.json)
and [final reconciliation](output/history/coverage_final.json) record the scope.
[The warehouse runbook](docs/warehouse_model.md) covers
account setup, read-only GCS integration, history tests, loading, and replay.

```sh
.venv/bin/python -m pip install -e '.[dev,gcp,warehouse]'
.venv/bin/python -m warehouse.load prepare --year 2026
# After account bootstrap and the documented GCS grant:
.venv/bin/python -m warehouse.check_history
.venv/bin/python -m warehouse.load load --year 2026
```

The loader uses an explicit COPY `FILES` list, verifies object generations
before and after loading, reconciles each pollutant, and promotes facts and
dimension versions in one transaction. Replaying the same input verifies the
warehouse ledger and returns `unchanged`. The older ANALYTICS live landing
definitions are superseded by S14's separate BRONZE and SILVER schemas.
The single-year commands above do not start additional historical jobs.

### Three-day collection review

The November 9–12 PurpleAir trial completed all 71 scheduled calls plus three
manual checks. GCS data and successful job logs reconcile to 9,672 distinct
reports and 29 skipped duplicates. AirNow covers every trial hour. See
[the review](docs/collection_review.md) for the historical trial and quality limits. The user approved a 20-sensor
three-minute campaign on December 4 through December 10 06:00 UTC. The exact
cohort and budget are saved in `config/collection_strategy.yaml`; deployment
evidence is recorded in `output/collection_review/deployment_20261204/`.

The follow-up review retains the 20-device cohort and documents the five
eligible reference-site gaps and per-device replacement actions. The poller
now supports a strict allowlist and response-time QC; the offline 72-hour
gate requires 1,368/1,440 successful calls and 65/72 accepted hours per retained
device. [The campaign runbook](docs/collection_campaign.md) gives paused
deployment, preflight, activation, and daily-review steps. The Python 3.15 image is pinned by digest. Collection is active from December 4
at 21:00 UTC / 15:00 Chicago; both the live preflight and first scheduled poll
returned 20 valid sensors, committed 20 rows, and used 165 points each.

### Silver hourly data and initial quality findings

The [final EDA report](docs/eda_final.md) consolidates the national EPA
distribution, Chicago monitor-year coverage, and a dated PurpleAir and
AirNow snapshot. The notebook and input checksum support replay without
warehouse access. The live sections can be refreshed after the last loads.

Live data continues through raw GCS → Dataproc/PySpark → Snowflake Bronze.
The hourly controller also refreshes `AIR_QUALITY.SILVER`: canonical PurpleAir
reports, QC-screened sampled hourly estimates with the extended EPA CF1
correction, and Chicago AirNow hours with explicit revision/withdrawal status.
Immutable Bronze lineage remains available; repeat refreshes are idempotent.

See [methods and operations](docs/purpleair_methods.md),
[initial source findings](docs/eda_findings.md), and
[actual Snowflake fixture checks](output/silver/history_check.json).
Reproduce source profiling with `.venv/bin/python -m analysis.quality` and
post-QC reason counts with `.venv/bin/python -m analysis.silver_quality`. Both
run read-only Snowflake queries and rewrite their evidence files, so they need
warehouse access.
The initial findings cover the loaded scope; historical coverage, venue matching
and cross-source validation must be reported separately.

To inspect processed data in Snowsight, choose role `AQ_LOADER`, warehouse
`AQ_XS`, then **Catalog → Explorer → AIR_QUALITY**. Open the relevant table or
view and its **Data Preview** tab:

| Data | Object |
| --- | --- |
| Accepted, corrected PurpleAir hours | `SILVER.PA_HOURLY_ACCEPTED` |
| All PurpleAir hours and quality flags | `SILVER.PA_HOURLY` |
| Chicago AirNow hours, including explicit missing/withdrawn status | `SILVER.AIRNOW_CHICAGO_HOURLY` |
| National EPA history | `ANALYTICS.FACT_EPA_HOURLY` |
| Chicago EPA monthly PM2.5 summary | `ANALYTICS.CHICAGO_PM25_MONTHLY` |

See [Snowflake's table preview instructions](https://docs.snowflake.com/en/user-guide/ui-snowsight-data-databases-table).

Use `concentration_usable` when selecting usable AirNow concentrations. The
December 6 02:20 UTC (December 5, 20:20 Chicago) Silver profile contains 10,911
distinct campaign reports, 10,837 usable reports and 529 accepted sensor-hours.
These are loaded-scope counts; the newest hours can await the next hourly
ingestion.

### PurpleAir–AirNow matching and correction validation

S17 matches the fixed 20-sensor cohort to 14 pre-reviewed AirNow PM2.5 stations:
17 sensors within 5 km, and 3 exploratory sensors at 5–10 km. The December 5
22:41 UTC frozen snapshot provides 445 paired sensor-hours. The primary holdout
contains 342 sensor-hours, aggregated to 226 reference-hours at 11 stations
across 21 UTC hours. MAE decreased from 7.692 to 1.422 µg/m³ and signed bias
from +7.677 to +0.612 after the fixed EPA correction. This short nearby-station
comparison is preliminary; it is not a verified collocation study.

See [the calibration report](docs/calibration_report.md) for the fixed UTC-date
split, quality exclusions, per-sensor results, plots and provenance. No local
model is fitted. Reproduce all metrics and plots offline from the retained
snapshot with one command (Python 3.15, `.[analysis]` extra installed):

```sh
.venv/bin/python -m analysis.calibration
```

The report documents how to extract a new read-only Snowflake snapshot without
overwriting the earlier evidence. The output is in `output/calibration/`.
Silver's corrected source tables remain the warehouse data to inspect.

### Chicago venue coverage

S18 loads ten approved parks into `AIR_QUALITY.ANALYTICS.DIM_VENUE`.
Five have primary EPA coverage within 5 km, four have exploratory coverage
within 10 km, and Jackson Park has a historical coverage gap. The morning
and afternoon windows are 06:00–09:00 and 16:00–19:00 Chicago time.
See [the venue coverage report](docs/venue_mapping.md) for the activity
points, source distances, reproducible commands and S19 handoff.

### Historical session comparison

S19 compares the five primary parks on 411 shared Chicago dates with the
same hours at each of four distinct EPA monitors. Garfield Park and Douglass
Park share the Liberty School monitor. The 16:00–19:00 window averaged
0.997–1.590 µg/m³ below 06:00–09:00 across the four series. Marquette Park
had the lowest pooled afternoon mean at 8.28 µg/m³. The
[findings report](docs/analysis_findings.md) gives the seasonal distributions,
paired differences, episodes and coverage. The
[initial two-park report](docs/analysis_findings_portage_humboldt.md) retains
the 494-date Portage–Humboldt comparison.

Reproduce the five-park report from the retained Snowflake snapshot.

```sh
.venv/bin/python -m analysis.scheduling
```

### Snowflake application views

S20 publishes the verified five-park S19 release through
`AIR_QUALITY.SERVING`. The seven views include the historical window
summary, seasonal distributions, paired contrasts, episodes, venue coverage,
corrected PurpleAir and preliminary AirNow. Streamlit and MCP use the
`APP_READER` role and `AQ_XS` warehouse. See the
[serving contract](docs/serving_views.md) for fields, scope filters, SQL
examples and deployment verification.

### Streamlit dashboard

Chicago Air Planner opens on **Plan a visit**, with a current park ranking
and suggestions for future dates based on historical PM2.5. The dashboard
also offers historical venue comparison, recent observations, data quality,
source methods, and an **Ask data** page that answers Chinese and English
project questions through MCP. The private Cloud Run deployment uses the
S20 reader role through Google workload identity federation. See the
[dashboard runbook and screenshots](docs/app/README.md) for access and debug
verification.

### Claude Desktop MCP

The local Chicago Air Planner server uses the same S20 view contract and
`APP_READER` role as the dashboard. It provides historical comparison,
episodes, live readings, coverage, park recommendations and bounded SELECT
queries. See the [Claude Desktop setup and question examples](docs/mcp.md).
