import pytest

pytest.importorskip("sqlglot")

from warehouse.mcp_sql import bounded_select
from warehouse.mcp_tools import normalized_keys


def test_limit_keeps_order_and_qualifies_all_view_sources():
    sql, cap = bounded_select(
        """WITH v AS (SELECT venue_key FROM coverage WHERE in_historical_comparison)
        SELECT c.venue_name FROM v JOIN serving.coverage c USING (venue_key)
        ORDER BY c.venue_name LIMIT 100""",
        2,
    )
    assert sql.count("AIR_QUALITY.SERVING.COVERAGE") == 2
    assert sql.endswith("ORDER BY c.venue_name LIMIT 3")
    assert cap == 2
    assert bounded_select("SELECT * FROM coverage LIMIT 1", 2)[0].endswith("LIMIT 1")
    assert (
        "LIKE '%Park%'"
        in bounded_select(
            "SELECT venue_name FROM coverage WHERE venue_name LIKE '%Park%'"
        )[0]
    )


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM coverage",
        "UPDATE coverage SET venue_name = 'A'",
        "CREATE TABLE demo AS SELECT * FROM coverage",
        "SHOW TABLES",
        "SELECT * FROM coverage; SELECT * FROM coverage",
        "SELECT * FROM ANALYTICS.FACT_EPA_HOURLY",
        "WITH x AS (SELECT * FROM SILVER.PA_HOURLY) SELECT * FROM x",
        "SELECT * FROM another_db.SERVING.COVERAGE",
        "SELECT * FROM TABLE(RESULT_SCAN(LAST_QUERY_ID()))",
        "SELECT * FROM IDENTIFIER('AIR_QUALITY.SERVING.COVERAGE')",
        "SELECT 1",
        "SELECT SYSTEM$WAIT(1) FROM coverage",
        "SELECT SOME_SCHEMA.SUM(epa_distance_km) FROM coverage",
        "SELECT * FROM coverage AT (OFFSET => -60)",
        "SELECT * FROM coverage UNION ALL SELECT * FROM coverage",
        "SELECT * FROM coverage LIMIT (SELECT 100)",
    ],
)
def test_ad_hoc_query_rejects_non_serving_inputs(sql):
    with pytest.raises(ValueError):
        bounded_select(sql)


def test_venue_keys_deduplicate_shared_park_requests():
    assert normalized_keys([" Douglass_Park ", "douglass_park", "garfield_park"]) == (
        "douglass_park",
        "garfield_park",
    )
    with pytest.raises(ValueError, match="venue keys"):
        normalized_keys([])
