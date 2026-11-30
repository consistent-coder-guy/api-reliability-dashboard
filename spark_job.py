"""Exp 10 - PySpark version of the main calculations (scalable path).
Reads the cleaned CSV written by the pipeline, computes per-endpoint percentiles + error rate,
flags endpoints against a latency threshold, and saves the result.
Run:  python spark_job.py      (needs Java + `pip install pyspark`)"""
from pyspark.sql import SparkSession, functions as F

import config

spark = SparkSession.builder.master("local[*]").appName("api-reliability").getOrCreate()
spark.sparkContext.setLogLevel("ERROR")

df = (spark.read.csv(str(config.OUT_DIR / "requests_clean.csv"), header=True, inferSchema=True)
      .withColumn("is_error", F.col("is_error").cast("boolean")))
print("Rows:", df.count()); df.printSchema()

result = (df.groupBy("endpoint_key")
          .agg(F.count("*").alias("requests"),
               F.sum(F.col("is_error").cast("int")).alias("errors"),
               F.percentile_approx("latency_ms", 0.50).alias("p50_ms"),
               F.percentile_approx("latency_ms", 0.95).alias("p95_ms"),
               F.percentile_approx("latency_ms", 0.99).alias("p99_ms"))
          .withColumn("error_rate_pct", F.round(F.col("errors") / F.col("requests") * 100, 2))
          .withColumn("flag", F.when(F.col("error_rate_pct") > 1.0, "High error rate")
                               .when(F.col("p95_ms") > 700, "Slow")
                               .otherwise("OK"))
          .orderBy(F.desc("error_rate_pct")))
result.show(truncate=False)
result.toPandas().to_csv(config.OUT_DIR / "spark_endpoint_summary.csv", index=False)
spark.stop()
