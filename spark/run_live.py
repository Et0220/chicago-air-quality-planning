"""Run bounded raw snapshots through Spark and reconcile Bronze Parquet output."""

import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from spark.io import parquet_files, write_json
from spark.live_contract import frame
from spark.normalize_live import ENVELOPE_SCHEMA, normalize


def read_bytes(spark, uri):
    if not uri.startswith("gs://"):
        return Path(uri).read_bytes()
    path = spark._jvm.org.apache.hadoop.fs.Path(uri)
    stream = path.getFileSystem(spark._jsc.hadoopConfiguration()).open(path)
    try:
        return bytes(spark._jvm.org.apache.commons.io.IOUtils.toByteArray(stream))
    finally:
        stream.close()


def write_lines(spark, uri, records):
    data = "".join(json.dumps(r) + "\n" for r in records).encode()
    if not uri.startswith("gs://"):
        Path(uri).parent.mkdir(parents=True, exist_ok=True)
        Path(uri).write_bytes(data)
        return
    path = spark._jvm.org.apache.hadoop.fs.Path(uri)
    stream = path.getFileSystem(spark._jsc.hadoopConfiguration()).create(path, False)
    try:
        stream.write(bytearray(data))
    finally:
        stream.close()


def execute(spark, manifest, output):
    if sys.version_info[:2] != (3, 15):
        raise RuntimeError("This project requires Python 3.15")
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    spark.conf.set("spark.sql.parquet.outputTimestampType", "TIMESTAMP_MICROS")
    spark.conf.set("spark.sql.legacy.timeParserPolicy", "CORRECTED")
    expected, paths = {}, []
    for source in manifest["sources"]:
        content = read_bytes(spark, source["input_uri"])
        if len(content) != source["bytes"]:
            raise ValueError("Raw snapshot byte count changed")
        if (
            source.get("md5")
            and base64.b64encode(hashlib.md5(content).digest()).decode()
            != source["md5"]
        ):
            raise ValueError("Raw snapshot checksum changed")
        records = frame(content, source)
        for r in records:
            key = (r["snapshot_id"], r["record_type"])
            expected[key] = expected.get(key, 0) + 1
        path = output + "/envelopes/" + records[0]["snapshot_id"] + ".jsonl"
        if path in paths:
            raise ValueError("Duplicate input snapshot")
        write_lines(spark, path, records)
        paths.append(path)
    if not paths:
        raise ValueError("Empty batch; do not start Spark")
    raw = spark.read.schema(ENVELOPE_SCHEMA).json(paths)
    normalized = normalize(raw)
    normalized.coalesce(4).write.mode("errorifexists").parquet(output + "/data")
    restored = spark.read.parquet(output + "/data")
    counts = {
        (r.snapshot_id, r.record_type): r["count"]
        for r in restored.groupBy("snapshot_id", "record_type").count().collect()
    }
    if counts != expected:
        raise ValueError("Bronze row reconciliation failed")
    count = sum(counts.values())
    if restored.select("record_id").distinct().count() != count:
        raise ValueError("Duplicate Bronze record identity")
    metrics = {
        "status": "verified",
        "input_fingerprint": manifest["input_fingerprint"],
        "row_count": count,
        "parse_error_rows": restored.filter("has_parse_errors").count(),
        "counts": [
            {"snapshot_id": s, "record_type": k, "rows": v}
            for (s, k), v in sorted(counts.items())
        ],
        "parquet_files": parquet_files(spark, output + "/data"),
        "spark_version": spark.version,
        "snapshot_count": restored.filter(F.col("record_type") == "snapshot").count(),
    }
    write_json(spark, output + "/metrics.json", metrics)
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    spark = SparkSession.builder.appName("live-bronze-normalize").getOrCreate()
    try:
        result = execute(
            spark, json.loads(Path(args.manifest).read_text()), args.output
        )
        print(json.dumps(result))
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
