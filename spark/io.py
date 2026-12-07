"""Small filesystem helpers shared by the live Spark driver and its tests."""

import json
from pathlib import Path


def write_json(spark, uri, value):
    payload = json.dumps(value, indent=2, sort_keys=True) + "\n"
    if not uri.startswith("gs://"):
        Path(uri).parent.mkdir(parents=True, exist_ok=True)
        Path(uri).write_text(payload)
        return
    path = spark._jvm.org.apache.hadoop.fs.Path(uri)
    stream = path.getFileSystem(spark._jsc.hadoopConfiguration()).create(path, False)
    try:
        stream.write(bytearray(payload.encode()))
    finally:
        stream.close()


def parquet_files(spark, uri):
    path = spark._jvm.org.apache.hadoop.fs.Path(uri)
    entries = path.getFileSystem(spark._jsc.hadoopConfiguration()).listFiles(path, True)
    files = []
    while entries.hasNext():
        item = entries.next()
        name = item.getPath().toString()
        if name.endswith(".parquet"):
            files.append({"uri": name, "bytes": item.getLen()})
    return sorted(files, key=lambda r: r["uri"])
