"""A failed annual job must not publish/load or start fresh queued work."""

import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from spark import backfill_epa as runner


def test_explicit_year_scope():
    assert runner.parse_years("2023-2025,2024") == [2025, 2024, 2023]
    for value in ["2025-2020", "1989", "2099", "2020-2021-2022"]:
        with pytest.raises(ValueError):
            runner.parse_years(value)


def test_regional_capacity_overrides_service_default():
    metrics = {
        "metrics": [
            {
                "metric": "dataproc.googleapis.com/data_compute_units",
                "consumerQuotaLimits": [
                    {
                        "quotaBuckets": [
                            {"effectiveLimit": "1000"},
                            {
                                "effectiveLimit": "30",
                                "dimensions": {"region": "us-central1"},
                            },
                        ]
                    }
                ],
            }
        ]
    }
    assert runner.dcu_limit_from(metrics) == 30
    with pytest.raises(ValueError, match="capacity"):
        runner.dcu_limit_from({})


def setup_worker(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(runner.storage, "Client", lambda **kw: client)
    state = {"batch": "same-batch", "status": "submitted"}
    monkeypatch.setattr(runner, "active_state", lambda *a: state)
    monkeypatch.setattr(runner.cloud_epa, "fingerprint", lambda *a: "same")
    monkeypatch.setattr(runner.cloud_epa, "resume", lambda *a: state)
    monkeypatch.setattr(
        runner.cloud_epa, "submit", lambda *a: pytest.fail("Must resume existing job")
    )
    args = SimpleNamespace(year=2025, image="digest", runtime="2.2", ttl_minutes=60)
    return args, {"project": "p"}, threading.Event()


def test_failed_spark_stops_queue_and_never_loads(monkeypatch):
    args, cfg, stop = setup_worker(monkeypatch)
    monkeypatch.setattr(runner, "request", lambda *a: {"state": "FAILED"})
    released = Mock()
    monkeypatch.setattr(runner.cloud_epa, "release_failed", released)
    monkeypatch.setattr(runner, "load", lambda *a: pytest.fail("Cannot load failure"))
    with pytest.raises(RuntimeError, match="FAILED"):
        runner.process_year(
            args, cfg, [], threading.Lock(), lambda *a, **kw: None, stop
        )
    assert stop.is_set()
    released.assert_called_once()
    assert runner.process_year(args, cfg, [], threading.Lock(), None, stop) == {
        "status": "not_started"
    }


def test_resume_success_publishes_before_loading(monkeypatch):
    args, cfg, stop = setup_worker(monkeypatch)
    monkeypatch.setattr(runner, "request", lambda *a: {"state": "SUCCEEDED"})
    order = []

    def finalize(*a):
        order.append("publish")
        return {
            "sources": [{"output_rows": 5}],
            "compute_and_shuffle_usd_estimate": 0.1,
        }

    def load(*a):
        order.append("load")
        return {"status": "loaded"}

    monkeypatch.setattr(runner.cloud_epa, "finalize", finalize)
    monkeypatch.setattr(runner, "load", load)
    result = runner.process_year(
        args, cfg, [], threading.Lock(), lambda *a, **kw: None, stop
    )
    assert result["status"] == "loaded" and order == ["publish", "load"]
    assert not stop.is_set()
