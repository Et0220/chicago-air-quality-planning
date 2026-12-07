"""Lossless record framing for S14; measurement conversion runs in Spark SQL.

The driver frames bounded JSON/CSV snapshots with the standard library so quoted
CSV newlines and physical duplicate rows retain deterministic source ordinals.
No analytical filtering, correction, aggregation, or revision selection occurs.
"""

import csv
import hashlib
import io
import json

CONTRACT_VERSION = "live-bronze-v1"
PREFIX = "staging/live/bronze"
POLLUTANTS = ("PM25", "OZONE", "NO2", "CO", "SO2", "PM10")
AQI_POLLUTANTS = ("PM25", "OZONE", "NO2", "PM10")
AIRNOW_FIELDS = {
    "AQSID",
    "SITENAME",
    "STATUS",
    "LATITUDE",
    "LONGITUDE",
    "COUNTRYCODE",
    "VALIDDATE",
    "VALIDTIME",
    "DATASOURCE",
    *POLLUTANTS,
    *(f"{p}_UNIT" for p in POLLUTANTS),
    *(f"{p}_AQI" for p in AQI_POLLUTANTS),
}


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def snapshot_id(source):
    return digest(
        [
            CONTRACT_VERSION,
            source["source"],
            source["source_uri"],
            str(source["source_generation"]),
            source.get("receipt_uri"),
            source.get("receipt_generation"),
        ]
    )


def strings(values):
    """Keep lexical CSV values and JSON scalar values; never truncate IDs."""
    return {
        k: v if isinstance(v, str) or v is None else json.dumps(v)
        for k, v in values.items()
    }


def frame(content, source):
    """One snapshot marker plus all observations and framing exceptions."""
    sid = snapshot_id(source)
    common = {
        key: source.get(key)
        for key in (
            "source",
            "source_uri",
            "source_generation",
            "retrieved_at_utc",
            "time_basis",
            "receipt_uri",
            "receipt_generation",
            "snapshot_hour_utc",
        )
    }
    common.update(snapshot_id=sid, contract_version=CONTRACT_VERSION)
    records = []
    row_count = 0
    complete = True

    def emit(kind, index, values, errors=(), pollutant=None, raw=None):
        records.append(
            {
                **common,
                "record_type": kind,
                "source_row_number": index,
                "record_id": digest([sid, kind, index, pollutant]),
                "pollutant": pollutant,
                "values": strings(values),
                "raw_record_json": json.dumps(values if raw is None else raw),
                "parse_errors": list(errors),
            }
        )

    try:
        text = content.decode("utf-8-sig")
        if source["source"] == "purpleair":

            def invalid_constant(value):
                raise ValueError(f"Invalid JSON constant: {value}")

            payload = json.loads(text, parse_constant=invalid_constant)
            fields, rows = payload["fields"], payload["data"]
            if (
                not isinstance(fields, list)
                or not fields
                or not all(isinstance(f, str) for f in fields)
                or len(fields) != len(set(fields))
                or not {"sensor_index", "last_seen"} <= set(fields)
                or not isinstance(rows, list)
            ):
                raise ValueError("invalid_purpleair_shape")
            for index, row in enumerate(rows, 1):
                row_count += 1
                if not isinstance(row, list) or len(row) != len(fields):
                    complete = False
                    emit("exception", index, {}, ["column_count"], raw=row)
                    continue
                values = dict(zip(fields, row))
                values["response_time_stamp"] = payload.get("time_stamp")
                emit("observation", index, values, pollutant="PM25")
        elif source["source"] == "airnow":
            reader = csv.reader(io.StringIO(text), strict=True)
            header = [c.strip().upper() for c in next(reader)]
            if len(header) != len(set(header)) or not AIRNOW_FIELDS <= set(header):
                raise ValueError("invalid_airnow_header")
            for index, row in enumerate(reader, 1):
                row_count += 1
                if len(row) != len(header):
                    complete = False
                    emit("exception", index, {}, ["column_count"], raw=row)
                    continue
                values = dict(zip(header, row))
                # Even all-null pollutant records survive. Silver decides which
                # values are observations and how complete snapshots withdraw keys.
                for pollutant in POLLUTANTS:
                    emit("observation", index, values, pollutant=pollutant)
        else:
            raise ValueError("Unsupported live source")
    except UnicodeError, ValueError, KeyError, TypeError, StopIteration, csv.Error:
        complete = False
        emit(
            "exception",
            row_count + 1,
            {},
            ["unparseable_snapshot"],
            raw={"source_uri": source["source_uri"], "bytes": len(content)},
        )
    observations = sum(r["record_type"] == "observation" for r in records)
    exceptions = sum(r["record_type"] == "exception" for r in records)
    emit("snapshot", 0, {})
    records[-1].update(
        raw_row_count=row_count,
        observation_count=observations,
        exception_count=exceptions,
        parse_complete=complete,
    )
    return records
