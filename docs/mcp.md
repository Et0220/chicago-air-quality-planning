# S22 Chicago Air Planner for Claude Desktop

The local MCP server exposes the same seven Snowflake S20 views as Streamlit.
It starts as a stdio subprocess with the project's Python 3.15 environment.
Each tool connects as `APP_READER`, disables secondary roles, and uses the
Snowflake query tag `air-quality:S22:mcp`. Source tables and backing schemas
are outside the role's grants. The launcher reads the project's local
`.env` with the existing Snowflake connection code.

Streamlit also starts this server as a subprocess on the
[Ask data page](app/README.md#ask-data). It routes Chinese and English
questions to the six typed tools below. The cloud subprocess uses
workload identity federation and the query tag `air-quality:S21:mcp`.

| Tool | Use |
| --- | --- |
| `list_venues` | Find venue keys and identify coverage gaps and shared references |
| `compare_venues` | Historical session means and paired differences by year, season, window, weekday name, or day group |
| `get_episodes` | Count and inspect elevated runs by Chicago start year and venue |
| `live_conditions` | Get the last matched PurpleAir and AirNow values, their hours and freshness |
| `recommend_park` | Rank parks using comparable fresh observations, or pick a park and session from historical EPA PM2.5 for a visit date |
| `coverage` | Explain assignments, distances, cohort membership and shared monitors |
| `run_sql` | Retrieve up to 100 rows from the S20 view allowlist with a bounded SELECT |

Use the typed tools for comparisons. For ad hoc SQL, the validator accepts a
single SELECT with allowed scalar and aggregate functions, nonrecursive CTEs,
and safe source references. It qualifies all physical sources in the
`AIR_QUALITY.SERVING` schema. DML, DDL, multiple statements, dynamic sources,
table functions, and sources outside the seven views fail before the
connection opens. A literal LIMIT is preserved when smaller than the requested
cap. Responses report truncation and Snowflake query IDs.

## Open in Claude Desktop

The generated [server entry](../output/mcp/claude_desktop_entry.json) uses
absolute paths to the virtual environment interpreter and server. The merge
command adds one named server and preserves the other Claude settings.
Claude Desktop reads the local server list at launch, so fully quit and
reopen it after the initial merge. The local connector is
`chicago-air-planner`. [Official Claude Desktop setup for MCP](https://py.sdk.modelcontextprotocol.io/get-started/real-host/).

```sh
.venv/bin/python -m pip install -e '.[mcp]'
.venv/bin/python mcp/configure_claude.py --install
```

The [serving contract](serving_views.md) describes the historical scope,
comparison directions, units and live data freshness. The server reports that
contract as query metadata and retains missing values.

## Example questions

| Question | Expected answer from the current release |
| --- | --- |
| Compare morning and afternoon PM2.5 at Portage and Marquette across all shared dates. | 411 dates. Portage 10.16 → 9.16 µg/m³. Marquette 9.33 → 8.28 µg/m³. |
| Do Garfield and Douglass share a monitor? | Both use Liberty School `17-031-6005-88101-03`. The distances are 2.89 km and 4.18 km. |
| Count the 2025 elevated episodes for Garfield and Douglass together. | 27 episodes. Use the shared monitor series once and filter by Chicago episode start year. |
| Why is Jackson Park missing from the historical comparison? | Coverage gap. The nearest eligible EPA site is about 10.84 km away. |
| What are the latest PurpleAir and AirNow readings associated with Marquette? | Report the source measurements with separate units, each observation hour, and each freshness status. |
| Which park currently has the best air condition? | Rank the fresh, same-hour observations from one source, using at least two independent monitors. List ties with the observed hour and coverage. |
| Which park should I visit tomorrow afternoon? | Recommend based on the target date's season, day type, and afternoon hours. Label the result as historical guidance. |

Run the protocol test from the repository using the same launch entry Claude
receives. It starts the server from a temporary directory, exercises all
seven tools, compares with the S19 release, and records the SQL guard results.

```sh
.venv/bin/python mcp/configure_claude.py
.venv/bin/python mcp/smoke.py
.venv/bin/python -m pytest tests/test_mcp_queries.py -q
```

Claude Desktop launched the process, completed its initialization handshake,
and received the tool-list response after restart. The five scenarios were
verified by calling the tools over stdio and checking the structured results.
[Claude Desktop connection](../output/mcp/claude_desktop_connection.json) ·
[Protocol verification and Snowflake query IDs](../output/mcp/protocol_verification.json).
