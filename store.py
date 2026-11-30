"""LOAD stage into SQL (Exp 5 + 7). Works with PostgreSQL or SQLite through SQLAlchemy."""
import logging
from datetime import datetime

import pandas as pd
from sqlalchemy import create_engine, text

import config

log = logging.getLogger("pipeline")


def get_engine():
    return create_engine(config.DB_URL)


def load_to_sql(engine, endpoints, deployments, clean, stats):
    endpoints.to_sql("endpoints", engine, if_exists="replace", index=False)
    deployments.to_sql("deployments", engine, if_exists="replace", index=False)
    clean.to_sql("requests_clean", engine, if_exists="replace", index=False, chunksize=2000)
    audit = pd.DataFrame([{
        "run_at": datetime.utcnow().isoformat(timespec="seconds"),
        "rows_raw": stats["rows_raw"], "duplicates_removed": stats["duplicates_removed"],
        "rows_rejected_other": stats["rows_rejected_other"], "rows_loaded": stats["rows_loaded"],
        "missing_latency": stats["missing_latency"], "outliers_flagged": stats["outliers_flagged"]}])
    audit.to_sql("pipeline_audit", engine, if_exists="replace", index=False)
    with engine.begin() as conn:
        conn.execute(text('CREATE UNIQUE INDEX IF NOT EXISTS ux_req_id ON requests_clean (request_id)'))
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_req_ts ON requests_clean ("timestamp")'))
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_req_ep ON requests_clean (endpoint_key)'))
    log.info("Loaded %d requests, %d endpoints, %d deployments into %s",
             len(clean), len(endpoints), len(deployments), engine.url.render_as_string(hide_password=True))
