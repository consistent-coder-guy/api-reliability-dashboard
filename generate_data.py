"""
Creates a realistic MOCK dataset with deliberate data problems:
  - duplicate request IDs (also across files)
  - 5 different timestamp formats
  - inconsistent endpoint/method casing, trailing slashes, spaces
  - missing / 'N/A' / negative latency, missing status codes, bad timestamps
Also writes endpoint metadata (service targets) and deployment events.
Story baked in: orders v2.4.1 (Day 2, 12:00) causes a latency + error regression,
hotfix v2.4.2 (Day 3, 06:00) fixes it, catalog v1.9.0 improves latency.
Run:  python generate_data.py
"""
import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from config import RAW_DIR

rng = np.random.default_rng(42)
START = datetime(2026, 11, 20, tzinfo=timezone.utc)
DAYS, ROWS_PER_DAY = 3, 5000
T0 = int(START.timestamp())

ENDPOINTS = [
    ("auth",     "POST", "/api/v1/login",           300, 99.9, 14),
    ("auth",     "POST", "/api/v1/token/refresh",   200, 99.5, 6),
    ("orders",   "GET",  "/api/v1/orders",          400, 99.5, 18),
    ("orders",   "POST", "/api/v1/orders",          600, 99.5, 9),
    ("payments", "POST", "/api/v1/payments",        800, 99.9, 8),
    ("catalog",  "GET",  "/api/v1/products",        250, 99.5, 25),
    ("catalog",  "GET",  "/api/v1/products/search", 500, 99.0, 14),
    ("users",    "GET",  "/api/v1/users/profile",   300, 99.5, 6),
]

def at(day, hour, minute=0):
    return T0 + day * 86400 + hour * 3600 + minute * 60

DEPLOYS = [
    ("D-101", "auth",    "v3.0.2", at(0, 15), "Dependency upgrade", "asha"),
    ("D-102", "orders",  "v2.4.1", at(1, 12), "New order validation + pricing rules", "rohan"),
    ("D-103", "orders",  "v2.4.2", at(2, 6),  "Hotfix: rollback pricing rules", "rohan"),
    ("D-104", "catalog", "v1.9.0", at(2, 9),  "Added product cache", "meera"),
]

def build():
    n = ROWS_PER_DAY * DAYS
    w = np.array([e[5] for e in ENDPOINTS], float); w /= w.sum()
    idx = rng.choice(len(ENDPOINTS), n, p=w)
    hw = 1 + 0.6 * np.sin((np.arange(24) - 8) / 24 * 2 * np.pi); hw /= hw.sum()
    ts = T0 + rng.integers(0, DAYS, n) * 86400 + rng.choice(24, n, p=hw) * 3600 + rng.integers(0, 3600, n)

    service = np.array([ENDPOINTS[i][0] for i in idx])
    method = np.array([ENDPOINTS[i][1] for i in idx])
    path = np.array([ENDPOINTS[i][2] for i in idx])
    slo_lat = np.array([ENDPOINTS[i][3] for i in idx], float)
    slo_av = np.array([ENDPOINTS[i][4] for i in idx], float)

    base_err = (1 - slo_av / 100) * 0.25
    base_err = np.where(path == "/api/v1/products/search", (1 - slo_av / 100) * 0.8, base_err)
    lat_mult = np.ones(n)

    bad = (service == "orders") & (ts >= at(1, 12)) & (ts < at(2, 6))
    lat_mult[bad] = 1.8
    base_err[bad] = 0.08
    lat_mult[(service == "catalog") & (ts >= at(2, 9))] = 0.8

    latency = rng.lognormal(np.log(slo_lat * 0.35), 0.5, n) * lat_mult
    latency[rng.random(n) < 0.002] *= 15
    is_err = rng.random(n) < base_err
    status = np.where(method == "POST", 201, 200)
    client = (~is_err) & (rng.random(n) < 0.03)
    status = np.where(client, rng.choice([400, 401, 404, 429], n), status)
    status = np.where(is_err, rng.choice([500, 502, 503, 504], n), status)

    df = pd.DataFrame({"request_id": [f"req-{100000 + i}" for i in range(n)], "ts": ts,
                       "method": method, "endpoint": path, "status_code": status.astype(object),
                       "latency_ms": np.round(latency, 1).astype(object)})
    return df

def fmt(epoch, k):
    d = datetime.fromtimestamp(int(epoch), tz=timezone.utc)
    return [d.strftime("%Y-%m-%dT%H:%M:%SZ"), d.strftime("%Y/%m/%d %H:%M:%S"),
            d.strftime("%d-%b-%Y %H:%M:%S"), str(int(epoch)), d.strftime("%d/%m/%Y %H:%M:%S")][k]

def make_dirty(df):
    n = len(df)
    dups = df.sample(frac=0.03, random_state=1).copy()
    df = pd.concat([df, dups], ignore_index=True)
    n = len(df)
    df["timestamp"] = [fmt(t, rng.integers(0, 5)) for t in df["ts"]]
    df = df.drop(columns="ts")
    ep = df["endpoint"].astype(object)
    r = rng.random(n)
    ep = np.where(r < 0.08, ep.str.upper(), ep)
    ep = np.where((r >= 0.08) & (r < 0.14), pd.Series(ep) + "/", ep)
    ep = np.where((r >= 0.14) & (r < 0.18), " " + pd.Series(ep), ep)
    df["endpoint"] = ep
    df["method"] = np.where(rng.random(n) < 0.1, df["method"].str.lower(), df["method"])
    r = rng.random(n)
    lat = df["latency_ms"].astype(object)
    lat[r < 0.012] = ""
    lat[(r >= 0.012) & (r < 0.016)] = "N/A"
    lat[(r >= 0.016) & (r < 0.019)] = -1
    df["latency_ms"] = lat
    df.loc[rng.random(n) < 0.002, "status_code"] = ""
    df.loc[rng.random(n) < 0.002, "timestamp"] = "NULL"
    return df.sample(frac=1, random_state=7).reset_index(drop=True)

if __name__ == "__main__":
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    df = make_dirty(build())
    size = -(-len(df) // 3)
    for i in range(3):
        df.iloc[i * size:(i + 1) * size].to_csv(RAW_DIR / f"requests_part{i + 1}.csv", index=False)
    meta = pd.DataFrame(ENDPOINTS, columns=["service", "method", "path", "slo_p95_ms", "slo_availability", "w"]).drop(columns="w")
    meta.insert(0, "endpoint_key", meta["method"] + " " + meta["path"])
    meta.to_csv(RAW_DIR / "endpoints.csv", index=False)
    deploys = [{"deployment_id": d[0], "service": d[1], "version": d[2],
                "deployed_at": datetime.fromtimestamp(d[3], tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "changes": [d[4]], "author": d[5]} for d in DEPLOYS]
    (RAW_DIR / "deployments.json").write_text(json.dumps(deploys, indent=2))
    print(f"Wrote {len(df)} request rows in 3 files, {len(meta)} endpoints, {len(deploys)} deployments -> {RAW_DIR}")
