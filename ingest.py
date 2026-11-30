"""EXTRACT stage  (Exp 1 - multi-CSV ingestion, Exp 3 - API/JSON source)."""
import json
import logging
from pathlib import Path

import pandas as pd
import requests

import config

log = logging.getLogger("pipeline")
EXPECTED_COLS = {"request_id", "timestamp", "method", "endpoint", "status_code", "latency_ms"}


def read_request_files(raw_dir=config.RAW_DIR) -> pd.DataFrame:
    """Read every requests_*.csv, validate columns, merge into one DataFrame."""
    files = sorted(Path(raw_dir).glob("requests_*.csv"))
    if not files:
        raise FileNotFoundError(f"No requests_*.csv in {raw_dir}. Run generate_data.py first.")
    frames = []
    for f in files:
        df = pd.read_csv(f, dtype=str, keep_default_na=False)
        if df.empty:
            log.warning("Skipping empty file %s", f.name)
            continue
        missing = EXPECTED_COLS - set(df.columns)
        if missing:
            raise ValueError(f"{f.name} is missing columns: {missing}")
        df["source_file"] = f.name
        log.info("Read %-20s rows=%d", f.name, len(df))
        frames.append(df)
    return pd.concat(frames, ignore_index=True)


def read_endpoints(path=config.RAW_DIR / "endpoints.csv") -> pd.DataFrame:
    return pd.read_csv(path)


def read_deployments(path=config.RAW_DIR / "deployments.json") -> pd.DataFrame:
    """Try the (optional) deployment API first, fall back to the saved JSON file."""
    records = None
    if config.DEPLOY_API_URL:
        try:
            resp = requests.get(config.DEPLOY_API_URL, timeout=10)
            resp.raise_for_status()
            records = resp.json()
            log.info("Deployments fetched from API (%d)", len(records))
        except Exception as exc:
            log.warning("Deployment API failed (%s) - using saved file", exc)
    if records is None:
        records = json.loads(Path(path).read_text())
    df = pd.DataFrame(records)
    df["deployed_at"] = pd.to_datetime(df["deployed_at"], utc=True).dt.tz_localize(None)
    df["changes"] = df["changes"].apply(lambda x: "; ".join(x) if isinstance(x, list) else str(x))
    return df
