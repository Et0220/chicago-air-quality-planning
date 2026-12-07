"""Exercise deployment-package isolation and API/lock boundaries."""

import base64
import hashlib
import json
import os
import subprocess
import sys
import zipfile
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from spark import cloud_live
from spark.dataproc_api import batch_body


def test_spark_submission_package_imports_without_the_repository(tmp_path):
    package = tmp_path / "live_spark.zip"
    with zipfile.ZipFile(package, "w") as archive:
        for file in cloud_live.CODE_FILES:
            archive.write(cloud_live.ROOT / file, file)
    script = (
        "import sys; "
        f"sys.path = [{str(package)!r}] + "
        f"[p for p in sys.path if p != {str(cloud_live.ROOT)!r}]; "
        "import spark.run_live; "
        f"assert spark.run_live.__file__.startswith({str(package)!r})"
    )
    subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(package)},
        check=True,
        capture_output=True,
        text=True,
    )


def test_release_cannot_unlock_a_running_batch(monkeypatch, tmp_path):
    folder = tmp_path / "output/live/test"
    folder.mkdir(parents=True)
    (folder / "submission.json").write_text(json.dumps({"status": "submitted"}))
    monkeypatch.setattr(cloud_live, "ROOT", tmp_path)
    monkeypatch.setattr(cloud_live, "request", lambda state: {"state": "RUNNING"})
    with pytest.raises(ValueError, match="FAILED/CANCELLED"):
        cloud_live.release_failed(SimpleNamespace(batch="test"), None)


def test_api_request_pins_runtime_inputs_identity_and_ttl():
    state = {
        "project": "test-project",
        "region": "us-central1",
        "scratch": "test-scratch",
        "output": "gs://test/result",
    }
    uris = {k: f"gs://test/{k}" for k in ("main", "package", "manifest")}
    body = batch_body(state, uris, "image@sha256:abc", "2.2", 10)
    assert body["environmentConfig"]["executionConfig"]["ttl"] == "600s"
    assert body["pysparkBatch"]["args"] == [
        "--manifest=manifest.json",
        "--output=gs://test/result",
    ]
    assert body["runtimeConfig"]["containerImage"] == "image@sha256:abc"


def test_receipt_metadata_cache_is_bound_to_raw_checksum():
    raw = b'{"retrieved_at_utc":"2026-12-04T21:00:00Z"}'
    calls = []

    def download(**kw):
        calls.append(kw)
        return raw

    receipt = SimpleNamespace(
        metadata={"receipt_json": raw.decode()},
        md5_hash=base64.b64encode(hashlib.md5(raw).digest()).decode(),
        generation=7,
        download_as_bytes=download,
    )
    assert cloud_live.receipt_event(receipt) == json.loads(raw)
    assert calls == []
    receipt.metadata["receipt_json"] = '{"retrieved_at_utc":"wrong"}'
    assert cloud_live.receipt_event(receipt) == json.loads(raw)
    assert calls == [{"if_generation_match": 7}]


def test_first_legacy_retrieval_survives_receipt_rollout():
    bucket = SimpleNamespace(name="data")
    raw = SimpleNamespace(
        name="raw/airnow/HourlyAQObs_2026120419_" + "a" * 64 + ".dat",
        bucket=bucket,
        generation=5,
        size=100,
        md5_hash="checksum",
        metadata={"first_retrieved_at_utc": "2026-12-04T20:40:00+00:00"},
        time_created=datetime(2026, 12, 4, 20, 40, tzinfo=UTC),
    )
    event = {
        "hour": "2026-12-04T19:00:00+00:00",
        "retrieved_at_utc": "2026-12-04T21:15:00+00:00",
        "raw_uri": "gs://data/" + raw.name,
        "source_generation": "5",
    }
    receipt = SimpleNamespace(
        name="raw/airnow/_receipts/one.json",
        bucket=bucket,
        generation=6,
        metadata={},
        download_as_bytes=lambda **kw: json.dumps(event).encode(),
    )
    client = SimpleNamespace(list_blobs=lambda *a, **kw: [raw, receipt])
    rows = cloud_live.discover(client, "data", {"airnow": "raw/airnow"})
    assert len(rows) == 2
    assert [r["time_basis"] for r in rows] == [
        "legacy_first_retrieval",
        "collector_retrieval",
    ]
    raw.metadata["first_retrieved_at_utc"] = event["retrieved_at_utc"]
    assert len(cloud_live.discover(client, "data", {"airnow": "raw/airnow"})) == 1


def test_packaging_accepts_reproducible_container_epoch_mtime(monkeypatch, tmp_path):
    source = tmp_path / "driver.py"
    source.write_text("print('driver')\n")
    os.utime(source, (0, 0))
    monkeypatch.setattr(cloud_live, "ROOT", tmp_path)
    monkeypatch.setattr(cloud_live, "CODE_FILES", ("driver.py",))
    package = tmp_path / "code.zip"
    cloud_live.package_code(package)
    with zipfile.ZipFile(package) as archive:
        assert archive.read("driver.py") == source.read_bytes()
        assert archive.getinfo("driver.py").date_time[0] == 1980
