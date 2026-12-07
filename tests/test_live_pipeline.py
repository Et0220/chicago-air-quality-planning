"""Recovery boundaries, bounded selection, and least-privilege cloud credentials."""

import json
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from google.api_core.exceptions import PreconditionFailed

from spark import cloud_live
from spark.dataproc_api import BatchNotFound
from spark.live_contract import PREFIX
from warehouse import connection
from warehouse import live_pipeline as pipeline


class Blob:
    def __init__(self, name):
        self.name, self.data, self.generation = name, None, 0

    def exists(self):
        return self.data is not None

    def upload_from_string(self, data, if_generation_match=None, **kw):
        if if_generation_match == 0 and self.exists():
            raise PreconditionFailed("already exists")
        self.data = data.encode() if isinstance(data, str) else data
        self.generation += 1

    def reload(self):
        assert self.exists()

    def download_as_bytes(self, if_generation_match=None):
        assert if_generation_match == self.generation
        return self.data

    def delete(self, if_generation_match):
        assert if_generation_match == self.generation
        self.data = None


class Storage:
    def __init__(self):
        self.objects = {}

    def bucket(self, name):
        return self

    def blob(self, name):
        return self.objects.setdefault(name, Blob(name))


def test_controller_never_steals_live_or_recently_completed_owner(monkeypatch):
    client = Storage()
    lock = client.blob(f"{PREFIX}/_locks/controller.json")
    lock.upload_from_string(json.dumps({"execution": "aq-live-sync-old"}))
    args = SimpleNamespace(bucket="data")
    for completed in [None, datetime.now(UTC) - timedelta(seconds=600)]:
        monkeypatch.setattr(pipeline, "execution_completed", lambda *a: completed)
        with pytest.raises(pipeline.Busy):
            with pipeline.controller_lease(args, client):
                pytest.fail("must not acquire")
        assert lock.exists()


def test_dead_owner_recovery_clears_only_matching_sql_mutex(monkeypatch):
    client = Storage()
    args = SimpleNamespace(bucket="data")
    lock = client.blob(f"{PREFIX}/_locks/controller.json")
    sql = client.blob(f"{PREFIX}/_locks/snowflake-bronze.json")
    silver_sql = client.blob(f"{PREFIX}/_locks/snowflake-silver.json")
    lock.upload_from_string(json.dumps({"execution": "aq-live-sync-old"}))
    sql.upload_from_string(json.dumps({"execution": "some-other-owner"}))
    monkeypatch.setattr(
        pipeline,
        "execution_completed",
        lambda *a: datetime.now(UTC) - timedelta(seconds=900),
    )
    with pytest.raises(pipeline.Busy):
        with pipeline.controller_lease(args, client):
            pass
    assert sql.exists() and lock.exists()
    sql.upload_from_string(json.dumps({"execution": "aq-live-sync-old"}))
    silver_sql.upload_from_string(json.dumps({"execution": "some-other-owner"}))
    with pytest.raises(pipeline.Busy):
        with pipeline.controller_lease(args, client):
            pass
    assert sql.exists() and silver_sql.exists() and lock.exists()
    silver_sql.upload_from_string(json.dumps({"execution": "aq-live-sync-old"}))
    with pipeline.controller_lease(args, client):
        assert lock.exists() and not sql.exists() and not silver_sql.exists()
    assert not lock.exists()


def test_recovery_state_is_saved_outside_ephemeral_container(monkeypatch, tmp_path):
    client = Storage()
    monkeypatch.setattr(cloud_live, "ROOT", tmp_path)
    state = {
        "batch": "batch1",
        "bucket": "data",
        "status": "ready",
        "request": {"pysparkBatch": {"args": ["x"]}},
    }
    cloud_live.persist_state(client, state)
    saved = pipeline.read_json(client.blob(f"{PREFIX}/_runs/batch1/submission.json"))
    assert saved == state
    assert (
        json.loads((tmp_path / "output/live/batch1/submission.json").read_text())
        == state
    )


def test_timed_out_submission_reuses_same_request_and_batch(monkeypatch):
    client = Storage()
    args = SimpleNamespace(batch=None, bucket="data", poll_seconds=1)
    state = {
        "batch": "same",
        "bucket": "data",
        "status": "ready",
        "request": {"pysparkBatch": {"args": ["original"]}},
    }
    requests = []

    def request(state, body=None):
        requests.append((state["batch"], body))
        if len(requests) == 1:
            raise BatchNotFound()
        return {"state": "SUCCEEDED"}

    monkeypatch.setattr(pipeline, "request", request)
    monkeypatch.setattr(cloud_live, "persist_state", lambda *a: None)
    monkeypatch.setattr(cloud_live, "finalize", lambda *a: {"status": "published"})
    result = pipeline.finish_batch(args, client, state, float("inf"))
    assert result["status"] == "published"
    assert requests == [("same", None), ("same", state["request"]), ("same", None)]


def test_failed_batch_is_released_and_not_published(monkeypatch):
    client = Storage()
    args = SimpleNamespace(batch=None, bucket="data", poll_seconds=1)
    released = []
    monkeypatch.setattr(pipeline, "request", lambda *a: {"state": "FAILED"})
    monkeypatch.setattr(
        cloud_live, "release_failed", lambda *a: released.append(args.batch)
    )
    with pytest.raises(RuntimeError, match="FAILED"):
        pipeline.finish_batch(args, client, {"batch": "bad"}, float("inf"))
    assert released == ["bad"]


def test_recent_sources_do_not_wait_behind_old_backlog(monkeypatch):
    now = datetime.now(UTC)
    sources = [
        {
            "source": kind,
            "source_uri": f"{kind}-{i}",
            "bytes": 1000,
            "retrieved_at_utc": (now - timedelta(hours=age)).isoformat(),
        }
        for kind in ("purpleair", "airnow")
        for i, age in enumerate([200, 100, 1])
    ]
    monkeypatch.setattr(cloud_live, "discover", lambda *a: sources)
    monkeypatch.setattr(cloud_live, "published_ids", lambda *a: set())
    monkeypatch.setattr(cloud_live, "snapshot_id", lambda r: r["source_uri"])
    args = SimpleNamespace(
        bucket="data", source="all", max_files=4, max_bytes=10000, recent_hours=2
    )
    selected = cloud_live.pending(args, None)
    assert {r["source_uri"] for r in selected[:2]} == {"purpleair-2", "airnow-2"}
    assert {r["source_uri"] for r in selected[2:]} == {"purpleair-0", "airnow-0"}


def test_old_source_cannot_displace_other_sources_recent_receipts(monkeypatch):
    now = datetime.now(UTC)
    sources = [
        {
            "source": kind,
            "source_uri": f"{kind}-{i}",
            "bytes": 1000,
            "retrieved_at_utc": (now - timedelta(hours=age)).isoformat(),
        }
        for i, (kind, age) in enumerate(
            [("purpleair", 200), ("purpleair", 100), ("airnow", 1), ("airnow", 0.5)]
        )
    ]
    monkeypatch.setattr(cloud_live, "discover", lambda *a: sources)
    monkeypatch.setattr(cloud_live, "published_ids", lambda *a: set())
    monkeypatch.setattr(cloud_live, "snapshot_id", lambda r: r["source_uri"])
    args = SimpleNamespace(
        bucket="data", source="all", max_files=2, max_bytes=10000, recent_hours=2
    )
    selected = cloud_live.pending(args, None)
    assert [r["source_uri"] for r in selected] == ["airnow-2", "airnow-3"]


def test_cloud_credentials_cannot_bootstrap_or_switch_loader_roles(monkeypatch):
    monkeypatch.setenv(
        "AIR_QUALITY_SNOWFLAKE_CREDENTIALS_JSON",
        json.dumps(
            {
                "account": "account",
                "user": "AQ_LIVE_SERVICE",
                "private_key": "test-only",
            }
        ),
    )
    for config, bootstrap in [
        ({"role": "AQ_LIVE_LOADER"}, True),
        ({"role": "AQ_LOADER"}, False),
    ]:
        with pytest.raises(ValueError, match="restricted"):
            connection.connect(config, bootstrap=bootstrap)


def test_cloud_credentials_override_personal_key_path(monkeypatch):
    import snowflake.connector

    monkeypatch.setenv(
        "AIR_QUALITY_SNOWFLAKE_CREDENTIALS_JSON",
        json.dumps(
            {
                "account": "account",
                "user": "AQ_LIVE_SERVICE",
                "private_key": "test-only",
            }
        ),
    )
    monkeypatch.setenv("AIR_QUALITY_SNOWFLAKE_PRIVATE_KEY_FILE", "/must/not/be/read")
    monkeypatch.setattr(snowflake.connector, "connect", lambda **kw: kw)
    kwargs = connection.connect(
        {
            "role": "AQ_LIVE_LOADER",
            "database": "AIR_QUALITY",
            "schema": "BRONZE",
            "warehouse": "AQ_XS",
        }
    )
    assert kwargs["user"] == "AQ_LIVE_SERVICE" and kwargs["role"] == "AQ_LIVE_LOADER"
    assert kwargs["private_key"] == "test-only" and "private_key_file" not in kwargs


def test_dead_preparation_recovers_and_submits_once_in_same_cycle(
    monkeypatch, tmp_path
):
    client = Storage()
    args = SimpleNamespace(bucket="data", timeout_seconds=10)
    monkeypatch.setattr(cloud_live, "ROOT", tmp_path)
    folder = tmp_path / "output/live/new"
    folder.mkdir(parents=True)
    (folder / "submission.json").write_text(json.dumps({"batch": "new"}))
    monkeypatch.setattr(pipeline, "controller_lease", lambda *a: nullcontext())
    monkeypatch.setattr(pipeline, "sync_published", lambda *a: [])
    monkeypatch.setattr(pipeline.silver, "refresh", lambda *a: {"status": "unchanged"})
    monkeypatch.setattr(pipeline, "resume_state", lambda *a: {"batch": "old"})
    calls = []

    def submit(*a):
        calls.append("submit")
        return {"batch": "new", "status": "submitted"}

    def finish(args, client, state, deadline):
        calls.append(state["batch"])
        return {
            "status": "failed_lock_released" if state["batch"] == "old" else "published"
        }

    monkeypatch.setattr(cloud_live, "submit", submit)
    monkeypatch.setattr(pipeline, "finish_batch", finish)
    result = pipeline.run(args, client, {})
    assert calls == ["old", "submit", "new"]
    assert (
        result["status"] == "success"
        and result["normalization"]["status"] == "published"
    )


def test_silver_only_does_not_submit_spark(monkeypatch):
    client = Storage()
    args = SimpleNamespace(bucket="data", silver_only=True)
    monkeypatch.setattr(pipeline, "controller_lease", lambda *a: nullcontext())
    monkeypatch.setattr(pipeline, "sync_published", lambda *a: [])
    monkeypatch.setattr(pipeline.silver, "refresh", lambda *a: {"status": "unchanged"})
    monkeypatch.setattr(
        cloud_live, "submit", lambda *a: pytest.fail("No Spark in Silver-only mode")
    )
    result = pipeline.run(args, client, {})
    assert result["silver_before"]["status"] == "unchanged"
    assert result["status"] == "success" and "submission" not in result


def test_published_silver_refreshes_even_when_next_spark_submission_fails(monkeypatch):
    client = Storage()
    args = SimpleNamespace(bucket="data")
    calls = []
    monkeypatch.setattr(pipeline, "controller_lease", lambda *a: nullcontext())
    monkeypatch.setattr(pipeline, "sync_published", lambda *a: [])
    monkeypatch.setattr(pipeline, "resume_state", lambda *a: None)
    monkeypatch.setattr(
        pipeline.silver, "refresh", lambda *a: calls.append("silver") or {}
    )

    def fail(*a):
        raise RuntimeError("submission unavailable")

    monkeypatch.setattr(cloud_live, "submit", fail)
    with pytest.raises(RuntimeError, match="submission unavailable"):
        pipeline.run(args, client, {})
    assert calls == ["silver"]
