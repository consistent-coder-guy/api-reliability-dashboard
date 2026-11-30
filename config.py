"""Central settings. Change DB_URL to use PostgreSQL (see README)."""
import os
from pathlib import Path

BASE = Path(__file__).parent
RAW_DIR = BASE / "data" / "raw"
OUT_DIR = BASE / "data" / "processed"
LOG_DIR = BASE / "logs"
for _d in (RAW_DIR, OUT_DIR, LOG_DIR):
    _d.mkdir(parents=True, exist_ok=True)

DB_URL = os.getenv("DB_URL", "sqlite:///" + (BASE / "data" / "reliability.db").as_posix())

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
MONGO_DB = "api_reliability"

DEPLOY_API_URL = os.getenv("DEPLOY_API_URL", "")

TIMESTAMP_FORMATS = [
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%d %H:%M:%S",
    "%Y/%m/%d %H:%M:%S",
    "%d-%b-%Y %H:%M:%S",
    "%d/%m/%Y %H:%M:%S",
]

ERROR_STATUS_MIN = 500
MIN_SAMPLES = 30
REGRESSION_P95_PCT = 20.0
REGRESSION_ERR_PP = 1.0
