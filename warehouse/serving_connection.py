"""Shared read-only Snowflake login for Streamlit and its MCP subprocess."""

import os
from pathlib import Path

from warehouse.connection import connect, environment, settings

ROOT = Path(__file__).resolve().parents[1]


def connect_reader(query_tag):
    if os.getenv("AIR_QUALITY_APP_AUTH") != "gcp":
        environment(ROOT / ".env")
        return connect(
            {
                **settings(),
                "role": "APP_READER",
                "schema": "SERVING",
                "query_tag": query_tag,
            }
        )

    import snowflake.connector

    return snowflake.connector.connect(
        account=os.environ["AIR_QUALITY_SNOWFLAKE_ACCOUNT"],
        user=os.getenv("AIR_QUALITY_APP_SNOWFLAKE_USER", "AQ_STREAMLIT"),
        role="APP_READER",
        authenticator="WORKLOAD_IDENTITY",
        workload_identity_provider="GCP",
        database="AIR_QUALITY",
        schema="SERVING",
        warehouse="AQ_XS",
        login_timeout=15,
        query_timeout=20,
        request_timeout=20,
        enable_server_session_keep_alive_auto_detection=False,
        session_parameters={
            "TIMEZONE": "UTC",
            "QUERY_TAG": query_tag,
            "STATEMENT_TIMEOUT_IN_SECONDS": 15,
        },
    )
