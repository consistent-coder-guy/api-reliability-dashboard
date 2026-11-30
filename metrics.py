"""Reliability maths: percentiles, error rates, error budget, pre/post deployment comparison."""
import numpy as np
import pandas as pd
from sqlalchemy import text

import config


def load_data(engine):
    req = pd.read_sql(text("SELECT * FROM requests_clean"), engine, parse_dates=["timestamp"])
    for c in ("is_error", "is_outlier", "latency_missing"):
        req[c] = req[c].astype(bool)
    endpoints = pd.read_sql(text("SELECT * FROM endpoints"), engine)
    deployments = pd.read_sql(text("SELECT * FROM deployments"), engine, parse_dates=["deployed_at"])
    audit = pd.read_sql(text("SELECT * FROM pipeline_audit"), engine)
    return req, endpoints, deployments, audit


def summarize(df, by="endpoint_key"):
    """requests, errors, error rate, p50/p95/p99 per group."""
    g = df.assign(err=df["is_error"].astype(int)).groupby(by)
    out = g.agg(requests=("request_id", "count"), errors=("err", "sum"),
                p50_ms=("latency_ms", lambda s: s.quantile(0.50)),
                p95_ms=("latency_ms", lambda s: s.quantile(0.95)),
                p99_ms=("latency_ms", lambda s: s.quantile(0.99)))
    out["error_rate_pct"] = out["errors"] / out["requests"] * 100
    return out


def endpoint_summary(df, endpoints):
    """Adds SLO targets and error-budget status."""
    s = summarize(df).join(endpoints.set_index("endpoint_key")[["service", "slo_p95_ms", "slo_availability"]])
    allowed = s["requests"] * (1 - s["slo_availability"] / 100)
    s["budget_consumed_pct"] = np.where(allowed > 0, s["errors"] / allowed * 100, np.nan)
    s["availability_pct"] = 100 - s["error_rate_pct"]
    s["latency_slo_met"] = s["p95_ms"] <= s["slo_p95_ms"]

    def status(r):
        if r["budget_consumed_pct"] >= 100 or not r["latency_slo_met"]:
            return "BREACH"
        if r["budget_consumed_pct"] >= 70 or r["p95_ms"] > 0.9 * r["slo_p95_ms"]:
            return "AT RISK"
        return "HEALTHY"
    s["status"] = s.apply(status, axis=1)
    return s.reset_index()


def _verdict(r):
    if min(r["requests_pre"], r["requests_post"]) < config.MIN_SAMPLES:
        return "LOW DATA"
    if r["p95_change_pct"] > config.REGRESSION_P95_PCT or r["error_rate_change_pp"] > config.REGRESSION_ERR_PP:
        return "REGRESSION"
    if r["p95_change_pct"] < -10 and r["error_rate_change_pp"] <= 0.2:
        return "IMPROVEMENT"
    return "NO CHANGE"


def compare_window(df, endpoints, deployed_at, service, hours=6):
    """Pre vs post windows of equal length around a deployment, for that service's endpoints."""
    t, h = pd.Timestamp(deployed_at), pd.Timedelta(hours=hours)
    keys = endpoints.loc[endpoints["service"] == service, "endpoint_key"]
    d = df[df["endpoint_key"].isin(keys)]
    pre = summarize(d[(d["timestamp"] >= t - h) & (d["timestamp"] < t)])
    post = summarize(d[(d["timestamp"] >= t) & (d["timestamp"] < t + h)])
    m = pre.join(post, lsuffix="_pre", rsuffix="_post", how="inner")
    m["p95_change_pct"] = (m["p95_ms_post"] - m["p95_ms_pre"]) / m["p95_ms_pre"] * 100
    m["error_rate_change_pp"] = m["error_rate_pct_post"] - m["error_rate_pct_pre"]
    m["verdict"] = m.apply(_verdict, axis=1)
    return m.reset_index()


def compare_all(df, endpoints, deployments, hours=6):
    rows = []
    for _, dep in deployments.iterrows():
        c = compare_window(df, endpoints, dep["deployed_at"], dep["service"], hours)
        c.insert(0, "deployment_id", dep["deployment_id"]); c.insert(1, "version", dep["version"])
        rows.append(c)
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def hourly(df, key):
    d = df[df["endpoint_key"] == key].copy()
    d["hour"] = d["timestamp"].dt.floor("h")
    h = d.assign(err=d["is_error"].astype(int)).groupby("hour").agg(
        requests=("request_id", "count"), errors=("err", "sum"),
        p95_ms=("latency_ms", lambda s: s.quantile(0.95)))
    h["error_rate_pct"] = h["errors"] / h["requests"] * 100
    return h.reset_index()


def findings(summary, comparisons, deployments, overall):
    """Auto-written interpretation (shown on the dashboard)."""
    out = [f"Overall: {overall['requests']:,} unique requests, {overall['error_rate_pct']:.2f}% server errors (5xx), "
           f"global p95 latency {overall['p95_ms']:.0f} ms."]
    br = summary[summary["status"] == "BREACH"]
    if len(br):
        out.append("SLO breaches: " + ", ".join(br["endpoint_key"]) + ".")
        w = br.sort_values("budget_consumed_pct", ascending=False).iloc[0]
        out.append(f"Worst error-budget burn: {w['endpoint_key']} used {w['budget_consumed_pct']:.0f}% of its budget.")
    ar = summary[summary["status"] == "AT RISK"]
    if len(ar):
        out.append("At risk (close to limit): " + ", ".join(ar["endpoint_key"]) + ".")
    if len(comparisons):
        for dep_id, g in comparisons.groupby("deployment_id"):
            v = g["verdict"].tolist()
            ver = g["version"].iloc[0]
            if "REGRESSION" in v:
                w = g.sort_values("p95_change_pct", ascending=False).iloc[0]
                out.append(f"{dep_id} ({ver}) caused a REGRESSION: {w['endpoint_key']} p95 changed "
                           f"{w['p95_change_pct']:+.0f}% and error rate {w['error_rate_change_pp']:+.2f} pp.")
            elif "IMPROVEMENT" in v:
                w = g.sort_values("p95_change_pct").iloc[0]
                out.append(f"{dep_id} ({ver}) IMPROVED latency: {w['endpoint_key']} p95 {w['p95_change_pct']:+.0f}%.")
            else:
                out.append(f"{dep_id} ({ver}) showed no significant change.")
    return out
