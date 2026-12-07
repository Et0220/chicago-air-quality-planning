"""Exercise the installed launch command against the real Snowflake release."""

import asyncio
import csv
import json
import math
from datetime import UTC, datetime
from pathlib import Path
from tempfile import gettempdir

from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "output/mcp"


async def smoke():
    fragment = json.loads((OUTPUT / "claude_desktop_entry.json").read_text())
    entry = fragment["mcpServers"]["chicago-air-planner"]
    launch = StdioServerParameters(**entry, cwd=gettempdir())
    s19 = ROOT / "output/scheduling/primary"
    snapshot = json.loads((s19 / "summary.json").read_text())
    expected = {
        (r["venue_key"], r["window"]): r
        for r in snapshot["distributions"]
        if r["season"] == r["day_type"] == "All"
    }
    evidence = []

    async with Client(launch, mode="legacy", read_timeout_seconds=60) as client:
        names = {t.name for t in (await client.list_tools()).tools}
        assert names == {
            "list_venues",
            "compare_venues",
            "get_episodes",
            "live_conditions",
            "recommend_park",
            "coverage",
            "run_sql",
        }

        async def call(tool, args=None):
            result = await client.call_tool(tool, args or {})
            if result.is_error or not result.structured_content:
                raise AssertionError(f"{tool}: {result.content}")
            assert result.structured_content["snowflake_role"] == "APP_READER"
            return result.structured_content

        roster = await call("list_venues")
        assert len(roster["venues"]) == 10
        assert sum(r["in_historical_comparison"] for r in roster["venues"]) == 5

        # Same default pair and release as the Streamlit comparison page.
        comparison = await call(
            "compare_venues", {"venue_keys": ["portage_park", "marquette_park"]}
        )
        values = comparison["window_means"]
        assert len(values) == 4 and len(comparison["between_monitor_differences"]) == 2
        for row in values:
            ref = expected[row["venue_key"], row["session_window"]]
            assert row["paired_days"] == ref["days"] == 411
            assert math.isclose(row["mean_pm25_ug_m3"], ref["mean"], abs_tol=1e-8)
        marquette = next(
            r
            for r in values
            if r["venue_key"] == "marquette_park" and r["session_window"] == "afternoon"
        )
        assert round(marquette["mean_pm25_ug_m3"], 2) == 8.28
        evidence.append(dict(case="compare_portage_and_marquette", result=comparison))
        print("1/5 Historical comparison matches the Streamlit release", flush=True)

        coverage = await call(
            "coverage", {"venue_keys": ["garfield_park", "douglass_park"]}
        )
        assert {r["epa_monitor_key"] for r in coverage["venues"]} == {
            "17-031-6005-88101-03"
        }
        assert all(r["shared_monitor"] for r in coverage["venues"])
        assert sorted(round(r["epa_distance_km"], 2) for r in coverage["venues"]) == [
            2.89,
            4.18,
        ]
        evidence.append(dict(case="shared_liberty_school", result=coverage))
        print("2/5 Shared monitor and distances match S18", flush=True)

        episodes = await call(
            "get_episodes",
            {
                "venue_keys": ["garfield_park", "douglass_park"],
                "years": [2025],
                "limit": 3,
            },
        )
        with (s19 / "episodes.csv").open(newline="") as handle:
            historical = [
                r
                for r in csv.DictReader(handle)
                if r["venue_key"] == "garfield_park"
                and r["start_local_date"].startswith("2025")
            ]
        assert episodes["episode_count"] == len(historical)
        assert episodes["elevated_observed_hours"] == sum(
            int(r["observed_hours"]) for r in historical
        )
        assert len(episodes["episodes"]) == 3 and episodes["truncated"]
        assert all(len(r["venue_keys"]) == 2 for r in episodes["episodes"])
        evidence.append(dict(case="shared_episodes_deduplicated", result=episodes))
        print("3/5 Shared episodes and row cap match S19", flush=True)

        gap = await call("coverage", {"venue_keys": ["jackson_park"]})
        jack = gap["venues"][0]
        assert not jack["in_historical_comparison"] and jack["epa_monitor_key"] is None
        assert jack["nearest_epa_distance_km"] > 10
        evidence.append(dict(case="jackson_coverage_gap", result=gap))
        print("4/5 Jackson coverage gap is explicit", flush=True)

        recent = await call("live_conditions", {"venue_keys": ["marquette_park"]})
        live = recent["venues"][0]
        assert live["venue_key"] == "marquette_park"
        assert live["purpleair_sensor_id"] is not None and live["airnow_site_id"]
        for source in ("purpleair", "airnow"):
            assert live[f"{source}_freshness"] in {
                "fresh",
                "stale",
                "newer_hour_ineligible",
                "no_accepted_hour",
                "no_usable_observation",
            }
            when = live[f"{source}_hour_utc"]
            if when:
                assert datetime.fromisoformat(when).utcoffset() == UTC.utcoffset(None)
        evidence.append(dict(case="mapped_live_conditions", result=recent))
        print("5/5 Live source timestamps and freshness are explicit", flush=True)

        current = await call("recommend_park")
        assert current["mode"] == "current"
        assert current["status"] in {"ranked", "insufficient_coverage"}
        if current["status"] == "ranked":
            assert current["compared_monitors"] >= 2 and current["observed_hour_utc"]
        plan = await call(
            "recommend_park", {"mode": "historical", "target_date": "2026-12-06"}
        )
        assert plan["status"] == "ranked" and plan["paired_days"] > 0
        assert (
            plan["basis"]["season"] == "Winter"
            and plan["basis"]["day_type"] == "Weekend"
        )
        print("Current ranking and future planning tool verified", flush=True)

        sql = await call(
            "run_sql",
            {"sql": "SELECT venue_key FROM coverage ORDER BY venue_key", "limit": 2},
        )
        assert len(sql["rows"]) == 2 and sql["truncated"]
        blocked = []
        for unsafe in ("DELETE FROM COVERAGE", "SELECT * FROM SILVER.PA_HOURLY"):
            failed = await client.call_tool("run_sql", {"sql": unsafe})
            assert failed.is_error
            blocked.append(unsafe)
        return {
            "status": "verified",
            "transport": "stdio",
            "protocol_mode": "legacy",
            "verified_at_utc": datetime.now(UTC).isoformat(),
            "tools": sorted(names),
            "operator_checks": evidence,
            "blocked_sql": blocked,
            "bounded_select": sql,
        }


if __name__ == "__main__":
    result = asyncio.run(smoke())
    (OUTPUT / "protocol_verification.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    )
