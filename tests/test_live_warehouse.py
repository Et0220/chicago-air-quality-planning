"""Delivery safety: exact scope, checksum guards, rollback and replay."""

from contextlib import nullcontext
from unittest.mock import MagicMock

import pytest

from spark.live_contract import CONTRACT_VERSION
from warehouse import live


def commit():
    batch = "aq-live-20261204120000-12345678"
    sid = "a" * 64
    return {
        "batch": batch,
        "contract_version": CONTRACT_VERSION,
        "status": "verified",
        "row_count": 2,
        "snapshot_count": 1,
        "snapshot_ids": [sid],
        "counts": [
            {"snapshot_id": sid, "record_type": "snapshot", "rows": 1},
            {"snapshot_id": sid, "record_type": "observation", "rows": 1},
        ],
        "files": [
            {
                "uri": f"gs://test/staging/live/bronze/batches/{batch}/part.parquet",
                "bytes": 10,
                "generation": "2",
                "md5": "checksum",
            }
        ],
    }


@pytest.mark.parametrize(
    "problem", ["path", "duplicate", "generation", "counts", "snapshot", "contract"]
)
def test_commit_rejects_wrong_scope_and_incomplete_counts(problem):
    value = commit()
    if problem == "path":
        value["files"][0]["uri"] = "gs://test/raw/foreign.parquet"
    elif problem == "duplicate":
        value["files"].append(value["files"][0])
    elif problem == "generation":
        value["files"][0]["generation"] = "not-a-version"
    elif problem == "counts":
        value["row_count"] += 1
    elif problem == "snapshot":
        value["snapshot_ids"] = []
    else:
        value["contract_version"] = "unknown"
    with pytest.raises(ValueError):
        live.validate_commit(value, "test")


def test_copy_is_exact_and_never_purges_sources():
    files, counts = live.validate_commit(commit(), "test")
    (statement,) = live.copy_statements(files)
    assert sum(counts.values()) == 2
    assert "PATTERN" not in statement
    assert "FILES=('batches/aq-live-20261204120000-12345678/part.parquet')" in statement
    assert "PURGE=FALSE" in statement and "ON_ERROR=ABORT_STATEMENT" in statement


def setup_loader(monkeypatch, tmp_path):
    snapshot = {"commit": commit(), "commit_sha256": "hash", "commit_generation": "3"}
    cur = MagicMock()
    cur.execute.return_value.fetchall.return_value = []
    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.cursor.return_value.__enter__.return_value = cur
    monkeypatch.setattr(live, "read_commit", lambda *args: snapshot)
    monkeypatch.setattr(live, "prepare", lambda *args: tmp_path)
    monkeypatch.setattr(live, "year_lock", lambda *args: nullcontext())
    monkeypatch.setattr(live, "verify_snapshot", lambda *args: None)
    monkeypatch.setattr(live, "connect", lambda *args: conn)
    monkeypatch.setattr(live, "stage", lambda *args: None)
    return cur


def test_failed_promotion_rolls_back_both_rows_and_ledger(monkeypatch, tmp_path):
    cur = setup_loader(monkeypatch, tmp_path)

    def fail(*args):
        raise ValueError("snapshot count mismatch")

    monkeypatch.setattr(live, "promote", fail)
    with pytest.raises(ValueError, match="snapshot count"):
        live.load(None, {"bucket": "test"}, commit()["batch"])
    statements = [call.args[0] for call in cur.execute.call_args_list]
    assert statements[-2:] == ["BEGIN", "ROLLBACK"]
    assert "COMMIT" not in statements


def test_replay_checks_existing_rows_without_copy(monkeypatch, tmp_path):
    cur = setup_loader(monkeypatch, tmp_path)
    cur.execute.return_value.fetchall.return_value = [("hash", "3", 2)]
    checked = []
    monkeypatch.setattr(live, "check_counts", lambda *args: checked.append(args[-1]))

    def unexpected_copy(*args):
        raise AssertionError("Replay must not COPY")

    monkeypatch.setattr(live, "stage", unexpected_copy)
    assert (
        live.load(None, {"bucket": "test"}, commit()["batch"])["status"] == "unchanged"
    )
    assert checked == ["LIVE_RECORD"]
