"""Chicago Air Planner's local, read-only MCP server."""

import importlib
import os
import sys
from functools import wraps
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

ROOT = Path(__file__).resolve().parents[1]

TOOLS = {
    "list_venues": "List parks, venue keys, EPA coverage, and shared monitor flags.",
    "compare_venues": (
        "Compare historical morning/afternoon PM2.5 on shared Chicago dates. "
        "Use keys from list_venues. Optional filters include Chicago year, "
        "season, window, and day type. "
        "Return means, counts, distances and signed paired differences."
    ),
    "get_episodes": (
        "Count and list historical episodes by venue and Chicago start year. "
        "Parks sharing a monitor count the same episode once."
    ),
    "live_conditions": (
        "Read latest mapped PurpleAir PM2.5 and preliminary AirNow AQI for venue keys. "
        "Use the observation hour, status and freshness when reporting a value."
    ),
    "recommend_park": (
        "Answer 'best air right now' or recommend a park and time for a future visit. "
        "Current mode ranks only fresh readings from the same source and hour "
        "with at least two distinct monitors. Use metric='aqi' for AirNow AQI. "
        "Historical mode uses matching season and day type for target_date "
        "and returns a planning baseline. Do not present the baseline as a forecast. "
        "Report all tied parks and any insufficient coverage."
    ),
    "coverage": (
        "Explain monitor assignments, distances, historical comparison membership, "
        "coverage gaps and shared stations for venue keys."
    ),
    "run_sql": (
        "Run a bounded SELECT against the seven S20 serving views. "
        "Overall scope uses season='All', day_type='All', and calendar_year IS NULL. "
        "The result limit defaults to 50 rows and is capped at 100."
    ),
}


def handle_errors(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc

    return wrapped


def main():
    # Desktop hosts start local servers from their own working directory.
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    os.environ.setdefault("AWS_EC2_METADATA_DISABLED", "true")
    service = importlib.import_module("warehouse.mcp_tools")
    app = MCPServer(
        "chicago-air-planner",
        title="Chicago Air Planner",
        log_level="WARNING",
        instructions=(
            "Answer park scheduling questions from the S20 read-only views. "
            "Report units, matched dates, distance and coverage. Paired changes "
            "are afternoon minus morning. Treat shared monitor results as "
            "one observation series. Report live freshness and timestamps. "
            "Use recommend_park for the best park now or for planning a visit. "
            "Use the typed tools before an ad hoc SQL query."
        ),
    )
    annotations = ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=True,
    )
    for name, description in TOOLS.items():
        app.tool(
            name=name,
            description=description,
            annotations=annotations,
            structured_output=True,
        )(handle_errors(getattr(service, name)))
    app.run(transport="stdio")


if __name__ == "__main__":
    main()
