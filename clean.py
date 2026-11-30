"""TRANSFORM stage (Exp 2 - data quality, Exp 4/7 - transformation)."""
import logging
from datetime import datetime

import pandas as pd

import config

log = logging.getLogger("pipeline")


def parse_timestamp(value):
    """Handle 5 formats + epoch seconds. Returns naive UTC Timestamp or NaT."""
    s = str(value).strip()
    if not s or s.lower() in ("nan", "null", "none"):
        return pd.NaT
    if s.isdigit():
        return pd.Timestamp(int(s), unit="s")
    for fmt in config.TIMESTAMP_FORMATS:
        try:
            return pd.Timestamp(datetime.strptime(s, fmt))
        except ValueError:
            continue
    return pd.NaT


def clean_requests(raw: pd.DataFrame, endpoints: pd.DataFrame):
    """Returns (clean_df, rejected_df, stats)."""
    df = raw.copy()

    df["request_id"] = df["request_id"].str.strip()
    df["method"] = df["method"].str.strip().str.upper()
    df["endpoint"] = df["endpoint"].str.strip().str.lower().str.rstrip("/")
    df["endpoint_key"] = df["method"] + " " + df["endpoint"]

    df["timestamp_parsed"] = df["timestamp"].map(parse_timestamp)

    df["status_num"] = pd.to_numeric(df["status_code"], errors="coerce")
    df["latency_num"] = pd.to_numeric(df["latency_ms"], errors="coerce")

    reason = pd.Series(pd.NA, index=df.index, dtype="object")

    def flag(mask, text):
        reason[mask & reason.isna()] = text

    order = df.sort_values("timestamp_parsed", na_position="last").index
    dup = df.loc[order].duplicated("request_id", keep="first")
    flag(dup.reindex(df.index), "duplicate_request_id")

    flag(df["timestamp_parsed"].isna(), "invalid_timestamp")
    flag(df["status_num"].isna() | ~df["status_num"].between(100, 599), "invalid_status_code")
    flag(df["latency_num"] < 0, "negative_latency")
    flag(~df["endpoint_key"].isin(endpoints["endpoint_key"]), "unknown_endpoint")

    rejected = raw.loc[reason.notna()].assign(reason=reason[reason.notna()])
    ok = df[reason.isna()].copy()

    clean = pd.DataFrame({
        "request_id": ok["request_id"],
        "timestamp": ok["timestamp_parsed"],
        "method": ok["method"],
        "endpoint": ok["endpoint"],
        "endpoint_key": ok["endpoint_key"],
        "status_code": ok["status_num"].astype(int),
        "latency_ms": ok["latency_num"],
        "source_file": ok["source_file"],
    })
    clean["latency_missing"] = clean["latency_ms"].isna()
    clean["is_error"] = clean["status_code"] >= config.ERROR_STATUS_MIN

    grp = clean.groupby("endpoint_key")["latency_ms"]
    q1, q3 = grp.transform(lambda s: s.quantile(.25)), grp.transform(lambda s: s.quantile(.75))
    clean["is_outlier"] = clean["latency_ms"] > (q3 + 1.5 * (q3 - q1))
    clean = clean.sort_values("timestamp").reset_index(drop=True)

    counts = rejected["reason"].value_counts().to_dict()
    stats = {
        "rows_raw": len(raw),
        "duplicates_removed": int(counts.get("duplicate_request_id", 0)),
        "rows_rejected_other": int(len(rejected) - counts.get("duplicate_request_id", 0)),
        "rows_loaded": len(clean),
        "missing_latency": int(clean["latency_missing"].sum()),
        "outliers_flagged": int(clean["is_outlier"].sum()),
        "reject_reasons": counts,
    }
    log.info("Clean: %s", {k: v for k, v in stats.items() if k != "reject_reasons"})
    log.info("Reject reasons: %s", counts)
    return clean, rejected.reset_index(drop=True), stats
