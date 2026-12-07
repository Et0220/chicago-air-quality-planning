"""Native Spark expressions for Bronze: retain raw values and flag parse errors."""

from pyspark.sql import functions as F
from pyspark.sql.types import (
    ArrayType,
    BooleanType,
    LongType,
    MapType,
    StringType,
    StructField,
    StructType,
)

ENVELOPE_SCHEMA = StructType(
    [
        StructField(n, StringType())
        for n in (
            "source",
            "source_uri",
            "source_generation",
            "retrieved_at_utc",
            "time_basis",
            "receipt_uri",
            "receipt_generation",
            "snapshot_hour_utc",
            "snapshot_id",
            "contract_version",
            "record_type",
            "record_id",
            "pollutant",
            "raw_record_json",
        )
    ]
    + [
        StructField("values", MapType(StringType(), StringType())),
        StructField("parse_errors", ArrayType(StringType())),
        StructField("parse_complete", BooleanType()),
    ]
    + [
        StructField(n, LongType())
        for n in (
            "source_row_number",
            "raw_row_count",
            "observation_count",
            "exception_count",
        )
    ]
)


def normalize(raw):
    pa = F.col("source") == "purpleair"
    obs = F.col("record_type") == "observation"

    def val(name):
        c = F.trim(F.element_at("values", F.lit(name)))
        return F.when(c != "", c)

    frame = raw.withColumns(
        {
            "sensor_id_raw": F.when(pa, val("sensor_index")),
            "report_epoch_raw": F.when(pa, val("last_seen")),
            "response_epoch_raw": F.when(pa, val("response_time_stamp")),
            "latitude_raw": F.when(pa, val("latitude")).otherwise(val("LATITUDE")),
            "longitude_raw": F.when(pa, val("longitude")).otherwise(val("LONGITUDE")),
            "pm25_cf1_a_raw": F.when(pa, val("pm2.5_cf_1_a")),
            "pm25_cf1_b_raw": F.when(pa, val("pm2.5_cf_1_b")),
            "humidity_pct_raw": F.when(pa, val("humidity")),
            "concentration_raw": F.when(
                ~pa, F.element_at("values", F.col("pollutant"))
            ),
            "aqi_raw": F.when(
                ~pa, F.element_at("values", F.concat("pollutant", F.lit("_AQI")))
            ),
            "airnow_site_id": F.when(~pa, val("AQSID")),
            "concentration_unit": F.when(
                ~pa, F.element_at("values", F.concat("pollutant", F.lit("_UNIT")))
            ),
            "is_outdoor": F.when(
                pa & val("location_type").isin("0", "1"), val("location_type") == "0"
            ),
            "validdate_raw": val("VALIDDATE"),
            "validtime_raw": val("VALIDTIME"),
        }
    )
    errors = []
    for name in (
        "latitude",
        "longitude",
        "pm25_cf1_a",
        "pm25_cf1_b",
        "humidity_pct",
        "concentration",
        "aqi",
    ):
        original = F.trim(F.col(name + "_raw"))
        value = F.expr(f"try_cast({name}_raw AS DOUBLE)")
        finite = value.isNotNull() & ~F.isnan(value) & (F.abs(value) != float("inf"))
        frame = frame.withColumn(name, F.when(finite, value))
        errors.append(
            F.when(
                obs & original.isNotNull() & (original != "") & ~finite,
                F.lit("invalid_" + name),
            )
        )
    frame = frame.withColumn(
        "sensor_id",
        F.when(
            F.col("sensor_id_raw").rlike(r"^[0-9]+$"),
            F.expr("try_cast(sensor_id_raw AS BIGINT)"),
        ),
    )
    errors.append(
        F.when(obs & pa & F.col("sensor_id").isNull(), F.lit("invalid_sensor_id"))
    )
    for field, target in (
        ("report_epoch_raw", "report_ts_utc"),
        ("response_epoch_raw", "response_ts_utc"),
    ):
        # Bound epochs before conversion, retaining invalid source strings.
        seconds = F.expr(f"try_cast({field} AS BIGINT)")
        frame = frame.withColumn(
            target,
            F.when(
                F.col(field).rlike(r"^[0-9]+$") & seconds.between(0, 253402300799),
                F.timestamp_seconds(seconds),
            ),
        )
        errors.append(
            F.when(obs & pa & F.col(target).isNull(), F.lit("invalid_" + field))
        )
    date = F.when(
        F.length("validdate_raw") == 8,
        F.regexp_replace("validdate_raw", r"/(\d{2})$", "/20$1"),
    ).otherwise(F.col("validdate_raw"))
    frame = frame.withColumns(
        {
            "observed_at_utc": F.try_to_timestamp(
                F.concat_ws(" ", date, F.col("validtime_raw")),
                F.lit("MM/dd/yyyy HH:mm"),
            ),
            "retrieved_at_utc": F.col("retrieved_at_utc").cast("timestamp"),
            "snapshot_hour_utc": F.col("snapshot_hour_utc").cast("timestamp"),
        }
    )
    errors.extend(
        [
            F.when(
                obs & ~pa & F.col("observed_at_utc").isNull(),
                F.lit("invalid_observed_at"),
            ),
            F.when(
                obs
                & ~pa
                & ~F.coalesce(
                    F.col("airnow_site_id").rlike(r"^(\d{9}|\d{12})$"), F.lit(False)
                ),
                F.lit("invalid_airnow_site_id"),
            ),
            F.when(
                obs & ~pa & (F.col("observed_at_utc") != F.col("snapshot_hour_utc")),
                F.lit("snapshot_hour_mismatch"),
            ),
        ]
    )
    frame = frame.withColumn(
        "parse_errors",
        F.concat(
            F.col("parse_errors"), F.filter(F.array(*errors), lambda e: e.isNotNull())
        ),
    )
    frame = frame.withColumn("has_parse_errors", F.size("parse_errors") > 0)
    frame = frame.drop("values", *[c for c in frame.columns if c.endswith("_raw")])
    return frame.withColumn(
        "record_hash",
        F.sha2(F.to_json(F.struct(*[F.col(c) for c in sorted(frame.columns)])), 256),
    )
