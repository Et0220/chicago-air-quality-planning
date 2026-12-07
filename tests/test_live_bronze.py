"""Bronze preserves source evidence, revisions, bad values and physical duplicates."""

import csv
import io
import json
from pathlib import Path

from spark.cloud_live import pending_sources
from spark.live_contract import AIRNOW_FIELDS, frame, snapshot_id


def source(kind="purpleair", generation="1", receipt=None):
    return {
        "source": kind,
        "source_uri": f"gs://test/raw/{kind}/sample",
        "source_generation": generation,
        "retrieved_at_utc": "2026-11-01T07:01:00Z",
        "time_basis": "collector_retrieval",
        "bytes": 100,
        "receipt_uri": receipt,
        "receipt_generation": "1" if receipt else None,
        "snapshot_hour_utc": "2026-11-01T06:00:00Z" if kind == "airnow" else None,
    }


def purpleair():
    return json.dumps(
        {
            "fields": [
                "sensor_index",
                "last_seen",
                "pm2.5_cf_1_a",
                "pm2.5_cf_1_b",
                "humidity",
                "location_type",
            ],
            "time_stamp": 1793513100,
            "data": [
                [123, 1793512800, -2, "bad", None, 0],
                [123, 1793512800, -2, "bad", None, 0],
                [124, "bad", 5, 6, 50, 1],
                [125],
            ],
        }
    ).encode()


def airnow(value="-0.7"):
    out = io.StringIO()
    fields = sorted(AIRNOW_FIELDS)
    writer = csv.DictWriter(out, fieldnames=fields)
    writer.writeheader()
    row = dict.fromkeys(fields, "")
    row.update(
        AQSID="017031000001",
        SITENAME='Test, "Chicago"\nStation',
        VALIDDATE="11/01/26",
        VALIDTIME="06:00",
        COUNTRYCODE="US",
        LATITUDE="41.9",
        LONGITUDE="-87.6",
        PM25=value,
        PM25_UNIT="UG/M3",
        OZONE_AQI="9",
        CO="NaN",
        CO_UNIT="PPM",
    )
    writer.writerow(row)
    return out.getvalue().encode()


def test_framing_preserves_duplicates_blanks_and_malformed_records():
    records = frame(purpleair(), source())
    assert len(records) == 5
    assert len({r["record_id"] for r in records}) == 5
    assert records[-1]["observation_count"] == 3
    assert records[-1]["exception_count"] == 1
    assert not records[-1]["parse_complete"]
    records = frame(airnow(), source("airnow"))
    assert len(records) == 7  # six pollutants, including absent values, plus snapshot
    assert records[0]["values"]["AQSID"] == "017031000001"
    assert records[0]["values"]["SITENAME"] == 'Test, "Chicago"\nStation'
    assert records[-1]["parse_complete"]
    for broken in (b"", b"\xff", b"<html>error</html>"):
        records = frame(broken, source("airnow"))
        assert records[-1]["parse_complete"] is False
        assert records[0]["record_type"] == "exception"


def test_a_b_a_receipts_are_distinct_and_late_revisions_remain_pending():
    a = source("airnow", "1", "gs://test/receipt/1")
    b = source("airnow", "2", "gs://test/receipt/2")
    a_again = source("airnow", "1", "gs://test/receipt/3")
    assert len({snapshot_id(r) for r in (a, b, a_again)}) == 3
    assert pending_sources([a, b, a_again], {snapshot_id(a)}, 10, 1000) == [b, a_again]
    assert pending_sources([a], {snapshot_id(a)}, 10, 1000) == []


def test_actual_spark_roundtrip_retains_source_values_and_utc(spark_session, tmp_path):
    from spark.run_live import execute

    sources = []
    for kind, body in (("purpleair", purpleair()), ("airnow", airnow())):
        path = tmp_path / (kind + ".raw")
        path.write_bytes(body)
        sources.append({**source(kind), "input_uri": str(path), "bytes": len(body)})
    output = str(tmp_path / "result")
    metrics = execute(
        spark_session, {"sources": sources, "input_fingerprint": "test"}, output
    )
    assert metrics["row_count"] == 12
    assert metrics["snapshot_count"] == 2
    assert metrics["parse_error_rows"] >= 4
    data = spark_session.read.parquet(output + "/data")
    pm = data.filter("source = 'airnow' AND pollutant = 'PM25'").first()
    assert pm.airnow_site_id == "017031000001"
    assert pm.concentration == -0.7
    assert pm.concentration_unit == "UG/M3"
    assert (
        data.filter("source = 'airnow' AND pollutant = 'PM10'").first().concentration
        is None
    )
    assert data.filter("source = 'airnow' AND pollutant = 'OZONE'").first().aqi == 9
    assert data.filter("source = 'purpleair' AND sensor_id = 123").count() == 2
    assert (
        data.filter("source = 'purpleair' AND sensor_id = 123").first().pm25_cf1_a == -2
    )
    assert data.filter(
        "source = 'airnow' AND pollutant = 'CO'"
    ).first().parse_errors == ["invalid_concentration"]
    data.createOrReplaceTempView("test_live")
    assert (
        spark_session.sql(
            "SELECT date_format(observed_at_utc, 'yyyy-MM-dd HH:mm') "
            "FROM test_live WHERE source = 'airnow' AND pollutant = 'PM25'"
        ).first()[0]
        == "2026-11-01 06:00"
    )
    assert json.loads(Path(output, "metrics.json").read_text())["row_count"] == 12
