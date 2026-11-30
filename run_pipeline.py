"""Driver: Extract -> Transform -> Load -> Verify.   Run:  python run_pipeline.py"""
import logging
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from sqlalchemy import text

import config
import ingest, clean, store
from notes_store import NoteStore


def setup_logging():
    fmt = "%(asctime)s | %(levelname)-7s | %(message)s"
    logging.basicConfig(level=logging.INFO, format=fmt, handlers=[
        logging.FileHandler(config.LOG_DIR / "pipeline.log", encoding="utf-8"),
        logging.StreamHandler(sys.stdout)])
    return logging.getLogger("pipeline")


def latency_boxplot(df):
    """Exp 2: outlier visual using Matplotlib."""
    d = df.dropna(subset=["latency_ms"])
    names = sorted(d["endpoint_key"].unique())
    groups = [d.loc[d["endpoint_key"] == k, "latency_ms"].values for k in names]
    plt.figure(figsize=(11, 5))
    plt.boxplot(groups)
    plt.yscale("log"); plt.xticks(range(1, len(names) + 1), names, rotation=30, ha="right")
    plt.title("Latency distribution per endpoint (log scale) - outliers visible"); plt.ylabel("ms")
    plt.tight_layout(); plt.savefig(config.OUT_DIR / "latency_boxplot.png"); plt.close()


def run_pipeline():
    log = setup_logging()
    log.info("=== PIPELINE START ===")
    raw = ingest.read_request_files()
    endpoints = ingest.read_endpoints()
    deployments = ingest.read_deployments()
    log.info("Extracted raw=%d endpoints=%d deployments=%d", len(raw), len(endpoints), len(deployments))
    clean_df, rejected, stats = clean.clean_requests(raw, endpoints)
    clean_df.to_csv(config.OUT_DIR / "requests_clean.csv", index=False)
    rejected.to_csv(config.OUT_DIR / "rejected_records.csv", index=False)
    latency_boxplot(clean_df)
    engine = store.get_engine()
    store.load_to_sql(engine, endpoints, deployments, clean_df, stats)
    ns = NoteStore()
    n_rej = ns.save_rejected(rejected)
    log.info("Notes/rejected backend: %s (rejected stored in Mongo: %d)", ns.backend, n_rej)
    with engine.connect() as c:
        n = c.execute(text("SELECT COUNT(*) FROM requests_clean")).scalar()
        d = c.execute(text("SELECT COUNT(DISTINCT request_id) FROM requests_clean")).scalar()
    assert n == d == len(clean_df), "Verification failed: duplicates or missing rows in DB"
    log.info("Verified: %d rows in DB, all request_ids unique", n)
    log.info("=== PIPELINE DONE ===")
    return stats


if __name__ == "__main__":
    run_pipeline()
