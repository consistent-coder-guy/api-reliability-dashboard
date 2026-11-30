"""Streamlit dashboard.  Run:  streamlit run app.py"""
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy import text

import config, metrics, store
from notes_store import NoteStore

st.set_page_config(page_title="API Performance & Error Budget", layout="wide")
COLORS = {"HEALTHY": "#2E8B57", "AT RISK": "#E0A100", "BREACH": "#C0392B"}


@st.cache_resource
def engine():
    return store.get_engine()


@st.cache_resource
def notes():
    return NoteStore()


@st.cache_data(show_spinner=False)
def load():
    return metrics.load_data(engine())


try:
    req, endpoints, deployments, audit = load()
except Exception:
    st.error("Database is empty. Run  `python generate_data.py`  then  `python run_pipeline.py`  first.")
    st.stop()

st.sidebar.header("Filters")
services = st.sidebar.multiselect("Service", sorted(endpoints["service"].unique()), default=sorted(endpoints["service"].unique()))
dmin, dmax = req["timestamp"].min().date(), req["timestamp"].max().date()
dr = st.sidebar.date_input("Date range", (dmin, dmax), min_value=dmin, max_value=dmax)
if isinstance(dr, tuple) and len(dr) == 2:
    d0, d1 = pd.Timestamp(dr[0]), pd.Timestamp(dr[1]) + pd.Timedelta(days=1)
else:
    d0, d1 = pd.Timestamp(dmin), pd.Timestamp(dmax) + pd.Timedelta(days=1)
keys_sel = endpoints.loc[endpoints["service"].isin(services), "endpoint_key"]
view = req[req["endpoint_key"].isin(keys_sel) & (req["timestamp"] >= d0) & (req["timestamp"] < d1)]
st.sidebar.caption(f"Database: {engine().url.get_backend_name()}  |  Notes store: {notes().backend}")

st.title("API Performance & Error Budget Dashboard")
if view.empty:
    st.warning("No data for the selected filters."); st.stop()

summary = metrics.endpoint_summary(view, endpoints)
overall = {"requests": len(view), "error_rate_pct": view["is_error"].mean() * 100, "p95_ms": view["latency_ms"].quantile(.95)}
comparisons = metrics.compare_all(req, endpoints, deployments, hours=6)

tab_over, tab_lat, tab_dep, tab_ev, tab_dq, tab_ops = st.tabs(
    ["Overview", "Latency", "Deployment impact", "Evidence", "Data quality", "Notes & SLO targets"])

with tab_over:
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Unique requests", f"{overall['requests']:,}")
    c2.metric("Error rate (5xx)", f"{overall['error_rate_pct']:.2f}%")
    c3.metric("Global p95 latency", f"{overall['p95_ms']:.0f} ms")
    c4.metric("Endpoints in breach", int((summary["status"] == "BREACH").sum()), delta=f"of {len(summary)}", delta_color="off")

    st.subheader("Key findings")
    for line in metrics.findings(summary, comparisons, deployments, overall):
        st.markdown(f"- {line}")

    st.subheader("Error budget consumed per endpoint")
    fig = px.bar(summary.sort_values("budget_consumed_pct", ascending=False), x="endpoint_key", y="budget_consumed_pct",
                 color="status", color_discrete_map=COLORS, labels={"budget_consumed_pct": "% of error budget used", "endpoint_key": ""})
    fig.add_hline(y=100, line_dash="dash", annotation_text="Budget exhausted (100%)")
    st.plotly_chart(fig, width="stretch")
    st.caption("Error budget = failures the SLO allows. Example: 99.5% availability on 2,000 requests allows 10 failures; 25 failures = 250% used.")

    cols = ["endpoint_key", "service", "requests", "errors", "error_rate_pct", "p50_ms", "p95_ms", "p99_ms",
            "slo_p95_ms", "slo_availability", "budget_consumed_pct", "status"]
    st.dataframe(summary[cols].round(2), width="stretch", hide_index=True)

    st.subheader("SQL view: errors per service (run inside the database)")
    q = """SELECT e.service, COUNT(*) AS requests,
                  SUM(CASE WHEN r.status_code >= 500 THEN 1 ELSE 0 END) AS errors
           FROM requests_clean r JOIN endpoints e ON r.endpoint_key = e.endpoint_key
           GROUP BY e.service ORDER BY errors DESC"""
    with st.expander("Show query"):
        st.code(q, language="sql")
    st.dataframe(pd.read_sql(text(q), engine()), hide_index=True)

with tab_lat:
    st.subheader("Latency percentiles vs SLO target")
    m = summary.melt(id_vars=["endpoint_key", "slo_p95_ms"], value_vars=["p50_ms", "p95_ms", "p99_ms"], var_name="percentile", value_name="ms")
    fig = px.bar(m, x="endpoint_key", y="ms", color="percentile", barmode="group", labels={"endpoint_key": ""})
    fig.add_trace(go.Scatter(x=summary["endpoint_key"], y=summary["slo_p95_ms"], mode="markers", name="p95 SLO target",
                             marker=dict(symbol="line-ew", size=26, line=dict(width=3, color="black"))))
    st.plotly_chart(fig, width="stretch")

    st.subheader("Hourly trend with deployment markers")
    key = st.selectbox("Endpoint", sorted(summary["endpoint_key"]), index=0, key="trend_ep")
    h = metrics.hourly(view, key)
    metric_choice = st.radio("Metric", ["p95_ms", "error_rate_pct"], horizontal=True)
    fig = px.line(h, x="hour", y=metric_choice, markers=True)
    svc = endpoints.loc[endpoints["endpoint_key"] == key, "service"].iloc[0]
    for _, d in deployments[deployments["service"] == svc].iterrows():
        fig.add_shape(type="line", x0=d["deployed_at"], x1=d["deployed_at"], y0=0, y1=1, yref="paper",
                      line=dict(color="red", dash="dash"))
        fig.add_annotation(x=d["deployed_at"], y=1, yref="paper", text=f"{d['deployment_id']} {d['version']}", showarrow=False, yanchor="bottom")
    st.plotly_chart(fig, width="stretch")

    st.subheader("Distribution and outliers (log scale)")
    fig = px.box(view.dropna(subset=["latency_ms"]), x="endpoint_key", y="latency_ms", log_y=True, labels={"endpoint_key": ""})
    st.plotly_chart(fig, width="stretch")

with tab_dep:
    st.subheader("Pre vs post deployment comparison")
    labels = {r["deployment_id"]: f"{r['deployment_id']} - {r['service']} {r['version']} @ {r['deployed_at']:%d %b %H:%M} - {r['changes']}"
              for _, r in deployments.iterrows()}
    dep_id = st.selectbox("Deployment", list(labels), format_func=labels.get)
    hours = st.slider("Window length (hours before and after)", 2, 12, 6)
    dep = deployments[deployments["deployment_id"] == dep_id].iloc[0]
    cmp_ = metrics.compare_window(req, endpoints, dep["deployed_at"], dep["service"], hours)
    if cmp_.empty:
        st.info("No traffic in this window.")
    else:
        for _, r in cmp_.iterrows():
            icon = {"REGRESSION": "🔴", "IMPROVEMENT": "🟢"}.get(r["verdict"], "⚪")
            st.markdown(f"{icon} **{r['endpoint_key']}** - {r['verdict']}: p95 {r['p95_ms_pre']:.0f} → {r['p95_ms_post']:.0f} ms "
                        f"({r['p95_change_pct']:+.0f}%), error rate {r['error_rate_pct_pre']:.2f}% → {r['error_rate_pct_post']:.2f}%")
        long = pd.concat([cmp_[["endpoint_key", "p95_ms_pre"]].rename(columns={"p95_ms_pre": "p95"}).assign(window="before"),
                          cmp_[["endpoint_key", "p95_ms_post"]].rename(columns={"p95_ms_post": "p95"}).assign(window="after")])
        st.plotly_chart(px.bar(long, x="endpoint_key", y="p95", color="window", barmode="group",
                               color_discrete_map={"before": "#7F8C8D", "after": "#2F5496"}, labels={"endpoint_key": "", "p95": "p95 latency (ms)"}),
                        width="stretch")
        st.dataframe(cmp_.round(2), width="stretch", hide_index=True)
    st.caption(f"Rule: REGRESSION if p95 rises > {config.REGRESSION_P95_PCT:.0f}% or error rate rises > {config.REGRESSION_ERR_PP} pp; "
               f"windows with < {config.MIN_SAMPLES} requests are marked LOW DATA.")

with tab_ev:
    st.subheader("Inspect the supporting records")
    c1, c2, c3 = st.columns(3)
    ep_sel = c1.selectbox("Endpoint", sorted(endpoints["endpoint_key"]), key="ev_ep")
    kind = c2.selectbox("Records", ["All", "Server errors (5xx)", "Slowest 100", "Outliers only", "Missing latency"])
    win = c3.selectbox("Time window", ["Whole period"] + [f"Around {k}" for k in labels])
    ev = req[req["endpoint_key"] == ep_sel]
    if win != "Whole period":
        d = deployments[deployments["deployment_id"] == win.replace("Around ", "")].iloc[0]
        ev = ev[(ev["timestamp"] >= d["deployed_at"] - pd.Timedelta(hours=6)) & (ev["timestamp"] < d["deployed_at"] + pd.Timedelta(hours=6))]
    if kind == "Server errors (5xx)":
        ev = ev[ev["is_error"]]
    elif kind == "Slowest 100":
        ev = ev.nlargest(100, "latency_ms")
    elif kind == "Outliers only":
        ev = ev[ev["is_outlier"]]
    elif kind == "Missing latency":
        ev = ev[ev["latency_missing"]]
    st.write(f"{len(ev):,} records")
    c1, c2 = st.columns([2, 1])
    c1.dataframe(ev.sort_values("timestamp").head(1000), width="stretch", hide_index=True)
    sc = ev["status_code"].value_counts().rename_axis("status_code").reset_index(name="count")
    c2.plotly_chart(px.bar(sc, x="status_code", y="count", title="Status codes"), width="stretch")
    st.download_button("Download these records (CSV)", ev.to_csv(index=False), file_name="evidence.csv")

with tab_dq:
    st.subheader("What the pipeline fixed")
    a = audit.iloc[0]
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Raw rows", f"{a['rows_raw']:,}"); c2.metric("Duplicates removed", f"{a['duplicates_removed']:,}")
    c3.metric("Rejected (invalid)", f"{a['rows_rejected_other']:,}"); c4.metric("Loaded", f"{a['rows_loaded']:,}")
    c5.metric("Missing latency (kept)", f"{a['missing_latency']:,}")
    try:
        rej = pd.read_csv(config.OUT_DIR / "rejected_records.csv", dtype=str, keep_default_na=False)
        rc = rej["reason"].value_counts().rename_axis("reason").reset_index(name="rows")
        st.plotly_chart(px.bar(rc, x="reason", y="rows", title="Rejected rows by reason"), width="stretch")
        st.dataframe(rej.head(500), width="stretch", hide_index=True)
    except FileNotFoundError:
        st.info("rejected_records.csv not found - run the pipeline.")
    st.markdown("Rejected rows are also stored in MongoDB (`rejected_records`) when it is running. "
                "Latency outliers are **flagged, not removed**, because slow requests are real evidence of problems.")

with tab_ops:
    ns = notes()
    st.subheader(f"Incident notes - CRUD on {ns.backend}")
    with st.form("add_note", clear_on_submit=True):
        c1, c2, c3 = st.columns(3)
        n_ep = c1.selectbox("Endpoint", sorted(endpoints["endpoint_key"]))
        n_sev = c2.selectbox("Severity", ["low", "medium", "high"])
        n_by = c3.text_input("Author", "student")
        n_txt = st.text_area("Note")
        if st.form_submit_button("Create note") and n_txt.strip():
            ns.add(n_ep, n_by, n_txt.strip(), n_sev); st.rerun()
    nd = ns.list()
    st.dataframe(nd.drop(columns="_id"), width="stretch", hide_index=True)
    if len(nd):
        pick = st.selectbox("Select note to edit/delete", nd["_id"], format_func=lambda i: nd.set_index("_id").loc[i, "text"][:60])
        row = nd.set_index("_id").loc[pick]
        new_txt = st.text_area("Edit text", row["text"], key="edit_txt")
        new_sev = st.selectbox("Edit severity", ["low", "medium", "high"], index=["low", "medium", "high"].index(row["severity"]), key="edit_sev")
        b1, b2 = st.columns(2)
        if b1.button("Update note"):
            ns.update(pick, new_txt, new_sev); st.rerun()
        if b2.button("Delete note"):
            ns.delete(pick); st.rerun()
        st.caption("Notes per severity (aggregation):"); st.dataframe(ns.severity_counts(), hide_index=True)

    st.subheader("Edit SLO targets (UPDATE in SQL)")
    ep_u = st.selectbox("Endpoint", sorted(endpoints["endpoint_key"]), key="slo_ep")
    cur = endpoints.set_index("endpoint_key").loc[ep_u]
    c1, c2 = st.columns(2)
    p95 = c1.number_input("p95 latency target (ms)", value=int(cur["slo_p95_ms"]), step=10)
    av = c2.number_input("Availability target (%)", value=float(cur["slo_availability"]), step=0.1, min_value=90.0, max_value=100.0)
    if st.button("Save SLO"):
        with engine().begin() as conn:
            conn.execute(text("UPDATE endpoints SET slo_p95_ms=:p, slo_availability=:a WHERE endpoint_key=:k"), {"p": p95, "a": av, "k": ep_u})
        st.cache_data.clear(); st.rerun()
