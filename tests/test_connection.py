"""Large COPY queries must not inherit the shorter control-request timeout."""

from unittest.mock import Mock

import snowflake.connector

from warehouse.connection import connect


def test_query_budget_outlasts_server_statement_and_queue_limits(monkeypatch):
    monkeypatch.setenv("AIR_QUALITY_SNOWFLAKE_ACCOUNT", "test-account")
    monkeypatch.setenv("AIR_QUALITY_SNOWFLAKE_USER", "test-user")
    monkeypatch.delenv("AIR_QUALITY_SNOWFLAKE_CREDENTIALS_JSON", raising=False)
    mocked = Mock()
    monkeypatch.setattr(snowflake.connector, "connect", mocked)
    connect({"database": "D", "schema": "S", "warehouse": "W", "role": "AQ_LOADER"})
    options = mocked.call_args.kwargs
    server = options["session_parameters"]
    assert options["query_timeout"] > (
        server["STATEMENT_TIMEOUT_IN_SECONDS"]
        + server["STATEMENT_QUEUED_TIMEOUT_IN_SECONDS"]
    )
    assert options["request_timeout"] < options["query_timeout"]
    assert "network_timeout" not in options
