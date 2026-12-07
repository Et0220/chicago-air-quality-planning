"""Promote S18 venue events with the existing SCD2 SQL and verify the result."""

import json

import sqlparse

from warehouse.connection import connect, environment, settings
from warehouse.sql import desired_versions_sql, scd_merge_body

CONFLICTS = """
SELECT COUNT(*) FROM event_input i JOIN dimension_event e
    ON i.kind = e.kind AND i.natural_key = e.natural_key
    AND i.effective_at_utc = e.effective_at_utc
WHERE i.row_hash <> e.row_hash
"""

CURRENT = """
SELECT d.venue_key, d.row_hash, d.venue_sk, d.monitor_key, d.distance_km,
    d.valid_from_utc
FROM dim_venue d JOIN event_input i ON i.natural_key = d.venue_key
WHERE d.is_current AND d.valid_to_utc IS NULL
ORDER BY d.venue_key
"""

CHECK_HISTORY = """
WITH ordered AS (
    SELECT d.*, LEAD(valid_from_utc) OVER (
        PARTITION BY venue_key ORDER BY valid_from_utc
    ) AS next_start
    FROM dim_venue d JOIN event_input i ON i.natural_key = d.venue_key
)
SELECT COUNT(*) FROM ordered
WHERE valid_to_utc IS DISTINCT FROM next_start
    OR is_current IS DISTINCT FROM (next_start IS NULL)
    OR valid_to_utc <= valid_from_utc
"""


def load(events):
    expected = {e["natural_key"]: e for e in events if e["kind"] == "venue"}
    if not events or len(expected) != len(events):
        raise ValueError("Expected one venue event per approved venue")
    environment()
    cfg = {**settings(), "role": "AQ_LOADER", "query_tag": "air-quality:S18:load"}
    with connect(cfg) as conn, conn.cursor() as cur:
        cur.execute(
            """CREATE TEMP TABLE event_input AS
            SELECT value:kind::VARCHAR AS kind,
                value:natural_key::VARCHAR AS natural_key,
                value:effective_at_utc::TIMESTAMP_NTZ(6) AS effective_at_utc,
                value:row_hash::VARCHAR AS row_hash, value:attributes AS attributes,
                value:source_uri::VARCHAR AS source_uri,
                value:source_generation::VARCHAR AS source_generation,
                value:effective_basis::VARCHAR AS effective_basis
            FROM TABLE(FLATTEN(input => PARSE_JSON(%s)))""",
            (json.dumps(events),),
        )
        cur.execute(desired_versions_sql("venue"))
        cur.execute(
            "DELETE FROM version_venue WHERE natural_key NOT IN "
            "(SELECT natural_key FROM event_input)"
        )
        cur.execute("BEGIN")
        try:
            if cur.execute(CONFLICTS).fetchone()[0]:
                raise ValueError(
                    "Another venue event has different data at this instant"
                )
            before = cur.execute(CURRENT).fetchall()
            dml = []
            for statement in sqlparse.split(
                scd_merge_body(("venue",), scope_to_input=True)
            ):
                cur.execute(statement)
                dml.append({"query_id": cur.sfqid, "rows_affected": cur.rowcount})
            actual = cur.execute(CURRENT).fetchall()
            if len(actual) != len(expected) or {
                key: digest for key, digest, *_ in actual
            } != {key: item["row_hash"] for key, item in expected.items()}:
                raise ValueError("Current warehouse venue state did not reconcile")
            for key, _, _, monitor, distance, _ in actual:
                attrs = expected[key]["attributes"]
                if monitor != attrs["monitor_key"] or distance != attrs["distance_km"]:
                    raise ValueError(f"Typed venue mapping did not reconcile: {key}")
            if cur.execute(CHECK_HISTORY).fetchone()[0]:
                raise ValueError("Venue SCD2 validity intervals did not reconcile")
            if (
                cur.execute(
                    "SELECT COUNT(*) FROM dim_venue WHERE venue_sk='0' "
                    "AND venue_key='_UNKNOWN' AND is_current"
                ).fetchone()[0]
                != 1
            ):
                raise ValueError("Missing unknown venue member")
            cur.execute("COMMIT")
        except BaseException:
            cur.execute("ROLLBACK")
            raise
        persisted = cur.execute(CURRENT).fetchall()
        if persisted != actual:
            raise ValueError("Committed venue rows changed after load")
        verification_query = cur.sfqid
    return {
        "status": "unchanged" if before == persisted else "loaded",
        "role": cfg["role"],
        "table": f"{cfg['database']}.{cfg['schema']}.DIM_VENUE",
        "current_venues_verified": len(persisted),
        "verification_query_id": verification_query,
        "dml": dml,
        "venues": [
            {
                "venue_key": key,
                "row_hash": digest,
                "venue_sk": sk,
                "monitor_key": monitor,
                "distance_km": distance,
                "valid_from_utc": started.isoformat() + "Z",
            }
            for key, digest, sk, monitor, distance, started in persisted
        ],
    }
