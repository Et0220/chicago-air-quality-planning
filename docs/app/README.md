# S21 Chicago Air Planner

The Streamlit app reads the seven S20 views with Snowflake role `APP_READER`.

## Plan a visit

The dashboard opens on **Plan a visit**. **Go now** recommends the park
or tied parks with the lowest recent reading. It uses a single source and
observation hour with fresh readings from at least two independent
monitors. It reports the measured hour, source and number of parks included.
Sites with older or missing observations are outside the ranking. Closely
matching values are tied at the precision shown, and parks mapped to the
same sensor are shown together.

**Plan ahead** suggests a park and a Chicago time window for a chosen
date. It ranks historical EPA PM2.5 means for the same season and day
type. The card shows the number of comparable dates and links to AirNow
for the Chicago-area forecast. The historical recommendation is a guide
for planning, and AirNow forecasts apply to a reporting area.
[AirNow forecast documentation](https://docs.airnowapi.org/webservices/).

[Visitor page screenshot](visit.png)

## Detailed dashboard

The **Compare** page defaults to Portage Park and Marquette Park. It shows the
shared date count, morning and afternoon means, paired differences, seasonal
quantiles, distances and elevated episodes. The main figure groups morning
and afternoon bars by park, labels the values, and shows mean PM2.5 on a
zero-based vertical axis. Garfield Park and Douglass Park share one chart
series and one episode count when both are selected.

**Year** offers **All years** and 1990–2026. All years pools the available
matched dates. The current five-park study has matched dates in 2025 and 2026,
so earlier years show a coverage message. **Day of week** offers All days,
Monday through Sunday, Weekday (Monday–Friday), and Weekend
(Saturday–Sunday), using Chicago local dates.

Live map has separate layers for corrected PurpleAir concentration and
preliminary AirNow NowCast AQI. Select a park to check its mapped observation.
Each reading shows its Chicago hour and freshness. The Refresh readings
button expires the live cache. Normal live queries cache for 90 seconds and
historical queries cache for five minutes.

Data quality lists all ten S18 locations and historical coverage, alongside
the frozen S17 correction check. Methods explains the sample, thresholds,
distances and source attribution.

## Ask data

Select **Ask data** in the navigation. Use a sample question or type a question
in Chinese or English. The page uses the [S22 MCP server](../mcp.md) to find
parks, compare historical PM2.5 by session, explain monitoring coverage,
count elevated episodes, and retrieve recent PurpleAir and AirNow readings.
Try “Which park currently has the best air condition?”, “明天下午去哪个公园空气最好？”
or “五个公园里哪个公园下午 PM2.5 均值最低？” The recommendation questions use
the same ranking method as the visitor page.

Expand **Query provenance · 查询来源** for the MCP tool name, the
historical release when available, and the Snowflake query IDs. The question
router supports these project topics without a separate model API. The MCP
process uses the same Snowflake reader role as the dashboard. The cloud
process connects through Google workload identity federation.

[Ask data screenshot](ask.png)

## Open the dashboard

With the project's Python 3.15 environment and the existing local Snowflake
login, install the app extra and start it from the repository.

```sh
.venv/bin/python -m pip install -e '.[app]'
.venv/bin/python -m streamlit run app/dashboard.py
```

The local server defaults to port 8501. Opening a page uses the local
Snowflake login with the restricted role. The Cloud Run revision uses
Google workload identity federation and a Snowflake service principal
with the same reader role. [Snowflake Google Cloud WIF](https://docs.snowflake.com/en/user-guide/workload-identity-federation).

The cloud service requires Cloud Run Invoker access. Use the project
operator's Google login and open it in a local browser through Cloud Run proxy.
[Google private service proxy](https://docs.cloud.google.com/run/docs/authenticating/developers).

```sh
gcloud run services proxy aq-streamlit --project final-team-514205 --region us-central1
```

The [deployment status](../../output/app/deployment.json) records the private
service URL, immutable image digest and ready revision. The Cloud Build
archive includes the dashboard, Streamlit theme, and the MCP runtime files.

## Debug and verification

```sh
.venv/bin/python -m pytest tests/test_streamlit.py tests/test_app_questions.py tests/test_mcp_queries.py tests/test_serving.py tests/test_scheduling.py -q
.venv/bin/python -m app.smoke_browser --url http://127.0.0.1:8501 --screenshots docs/app
```

For the smoke test, install the `browser-test` extra and Playwright Chromium,
or pass `--executable` with the local Chrome executable. The browser script
checks the current S19 release, both map layers, manual refresh, empty
filters, Methods, mobile width, bilingual MCP answers, query provenance,
and clearing the chat. It covers the visitor recommendation page, the
vertical comparison bars and the current and future recommendation questions.
The tests also simulate a Snowflake error and check shared series and missing
live readings.

The same browser flow passed against the private Cloud Run revision.
The health endpoint returned 403 to anonymous requests and 200 to the
authenticated operator. Snowflake recorded successful `WORKLOAD_IDENTITY`
logins and queries as `AQ_STREAMLIT` using `APP_READER` and `AQ_XS`.
The focused regression suite passed 55 tests. Debugging tightened the
navigation focus styles, kept labels inside the comparison figure and
corrected the Streamlit test entrypoint path.

[Local browser checks](../../output/app/browser_debug.json) ·
[Cloud browser checks](../../output/app/cloud_browser_debug.json) ·
[Snowflake identity evidence](../../output/app/cloud_identity_check.json) ·
[Compare screenshot](compare.png) · [Live map screenshot](live_map.png) ·
[Data quality screenshot](quality.png) · [Mobile screenshot](mobile.png).

The **Ask data** update passed 40 focused tests and the browser flow both
locally and on Cloud Run revision `aq-streamlit-00002-z8n`. The question page
also fit a 390 px viewport with the answer and input visible. Snowflake
recorded 20 successful MCP statements using `APP_READER` and successful
workload identity logins. The Claude Desktop launch still passed its
six-tool stdio check.

[Ask data local checks](../../output/app/ask_browser_debug.json) ·
[Ask data cloud checks](../../output/app/ask_cloud_browser_debug.json) ·
[MCP Snowflake identity evidence](../../output/app/ask_cloud_identity.json)

The visitor recommendation, customer questions and comparison chart update
passed 44 focused tests and browser checks locally and on Cloud Run revision
`aq-streamlit-00004-dlh`. On a 390 px viewport, changing the visit date
recalculated the recommendation, and selecting five parks showed four
monitor series without horizontal overflow. The MCP stdio smoke test
verified all seven tools. Cloud verification recorded 47 successful
statements using `APP_READER`.

[Visitor update local checks](../../output/app/visit_browser_debug.json) ·
[Visitor update cloud checks](../../output/app/visit_cloud_browser_debug.json) ·
[Visitor update Snowflake evidence](../../output/app/visit_cloud_identity.json)

The year and weekday filters were verified on Cloud Run revision
`aq-streamlit-00005-fnh`. With All years selected, the app shows 411 shared
dates overall, 58 Mondays, 293 weekdays, and 118 weekend days. Selecting
2026 and Sunday shows 13 dates. Selecting 1990 shows the coverage message.

[Filter browser checks](../../output/app/weekday_cloud_browser_debug.json) ·
[Snowflake weekday reconciliation](../../output/serving/weekday_verification.json)

## Reading the recommendations

- **Plan ahead** uses the historical means for the chosen season and day type and shows how many dates they rest on. The number can be small (for example about 30 dates for a winter weekend), and the card does not show an interval, so differences of a few tenths of a µg/m³ should be read as ties. The whole-period confidence intervals are in the [scheduling findings](../analysis_findings.md#how-certain-is-the-afternoon-advantage).
- **Go now** ranks only parks that have a fresh reading from at least two independent monitors, so it can compare fewer than ten parks (the screenshot shows 2 of 10). Parks without a qualifying live source or with a stale reading are left out of the ranking; the Data quality page shows coverage and the gaps.

