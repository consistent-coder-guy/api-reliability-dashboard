# API Performance & Error Budget Dashboard  (DEVL end-sem mini project)

Deduplicates API request logs, fixes mixed timestamp formats, loads clean data into SQL,
computes latency percentiles / error rates / error budget, compares pre- vs post-deployment
windows, and shows endpoint-level evidence in a Streamlit dashboard.

## 1. Setup in VS Code (Windows / Mac / Linux)
1. Install Python 3.10+, VS Code (with the Python extension).
2. Open the project folder in VS Code → Terminal → New Terminal.
3. Create a virtual environment and install packages:
   ```
   python -m venv venv
   venv\Scripts\activate          # Mac/Linux:  source venv/bin/activate
   pip install -r requirements.txt
   ```
   (`pyspark` is only needed for Experiment 10 and needs Java installed. Skip it if it causes trouble.)

## 2. Run order
```
python generate_data.py      # creates mock CSVs + endpoints + deployments  (data/raw)
python run_pipeline.py       # Extract -> Transform -> Load -> Verify       (logs/pipeline.log)
streamlit run app.py         # dashboard opens at http://localhost:8501
python spark_job.py          # optional: same percentiles computed with PySpark
```
Out of the box it uses **SQLite** so it works immediately.

## 3. Switch to PostgreSQL (do this for the exam – Exp 5/6/7/11)
1. Install PostgreSQL + pgAdmin. In pgAdmin create a database called `api_reliability`.
2. Set the connection string, then re-run the pipeline and dashboard **in the same terminal**:
   - Windows PowerShell: `$env:DB_URL="postgresql+psycopg2://postgres:YOUR_PASSWORD@localhost:5432/api_reliability"`
   - Mac/Linux: `export DB_URL="postgresql+psycopg2://postgres:YOUR_PASSWORD@localhost:5432/api_reliability"`
3. `python run_pipeline.py` → tables appear in pgAdmin. Run the queries in `queries.sql` there for screenshots.

## 4. Turn on MongoDB (Exp 8/9)
Start MongoDB (`mongod`, or the Windows service) and re-run `python run_pipeline.py`.
The log will say `backend: mongodb`; rejected rows go to collection `rejected_records`,
and the dashboard's **Notes** tab does Create/Read/Update/Delete + aggregation on `incident_notes`.
Check it in MongoDB Compass (database `api_reliability`). If Mongo is off, a JSON file is used instead.

## 5. Which experiment is used where
| Exp | Concept | Where in the project |
|---|---|---|
| 1 | Read/merge multiple CSVs | `ingest.read_request_files` (3 files, `concat(ignore_index=True)`, column validation) |
| 2 | Data quality + Matplotlib | `clean.py` (dedupe, timestamps, standardise text, nulls, IQR outliers); `latency_boxplot.png`; Data-quality tab |
| 3 | API / JSON data + charts | `ingest.read_deployments` (JSON, optional API URL with fallback); Plotly charts |
| 4 | ETL with logging | `run_pipeline.py` (extract → transform → load, `logs/pipeline.log`) |
| 5 | PostgreSQL loading | `store.load_to_sql`, indexes, unique index on `request_id` |
| 6 | CRUD with relational tables | Tables `endpoints`, `deployments`, `requests_clean` (keys relate them); SLO **UPDATE** in dashboard |
| 7 | Pipeline: pandas + SQLAlchemy `to_sql` | `store.py` (`if_exists="replace"` makes reruns safe/idempotent) |
| 8 | pymongo ops | `notes_store.py`: insert_one/many, find, update_one, delete_one, `$group` aggregate |
| 9 | App on MongoDB | Incident notes + rejected-records audit store |
| 10 | PySpark | `spark_job.py` (SparkSession, groupBy, percentile_approx, when) |
| 11 | SQL insights + BI dashboard | `queries.sql`, SQL panel in dashboard, Streamlit dashboard (Power BI can connect to the same PostgreSQL tables) |
| 12 | Cloud pipeline tools | Report section: how this maps to the cloud (see §8) |

## 6. Key calculations (be ready to explain)
- **Dedup**: sort by parsed timestamp, keep first row per `request_id`.
- **Error rate** = 5xx requests / total requests (4xx are client errors, not counted).
- **Percentiles**: p50 (typical), p95 (what 1 in 20 users sees), p99 (tail). Averages hide tail problems.
- **Error budget**: SLO 99.5% availability ⇒ 0.5% of requests may fail.
  `budget used % = errors / (requests × (1 − SLO)) × 100`. ≥100% = breach.
- **Pre/post deployment**: equal windows (default 6 h) before and after `deployed_at`, for that service's endpoints.
  Regression if p95 up > 20% or error rate up > 1 percentage point; windows with < 30 requests = LOW DATA.

## 7. What the mock data shows (the "interpretation")
- 15,450 raw rows → 450 duplicates removed, 115 invalid rows rejected, 14,885 loaded.
- `orders` v2.4.1 (D-102) raised p95 by ~85–105% and 5xx rate from ~0% to ~9%; hotfix v2.4.2 (D-103) reversed it.
- Both `orders` endpoints exhausted their error budget; `products/search` is at risk (79% used).
- Cache release v1.9.0 (D-104) cut `products` p95 by ~18%.

## 8. Cloud mapping for the report (Exp 12)
Ingest raw logs to cloud storage → **AWS Glue / Data Fusion / Data Factory** does the clean + dedupe ETL
(visual/serverless) → large-scale percentile jobs on **Dataproc / Glue Spark** (like `spark_job.py`) →
load to a warehouse (BigQuery/Redshift/Synapse or managed PostgreSQL) → BI dashboard.

## 9. Honest limitations (good to mention in viva)
- Data is mock but generated with realistic problems. Real logs would be much larger (hence Spark).
- All timestamps are assumed UTC; `dd/mm/YYYY` is assumed day-first for that source.
- Latency outliers are flagged, not deleted (they are real slow requests).
- Missing latency is kept as NULL, not imputed, so percentiles are not distorted.
- Percentile maths in the dashboard is pandas; SQL (`percentile_cont`) and Spark give the same values (Spark is approximate).

## 10. Viva prep (short answers)
- *Why dedupe by request_id?* Retries/double logging inflate traffic and distort rates.
- *Why p95 not average?* Average hides the slow tail users actually feel.
- *Why SQLAlchemy?* One code path for PostgreSQL and SQLite; `to_sql` loads a DataFrame.
- *Why MongoDB here?* Notes and rejected rows are flexible, schema-less documents; metrics need SQL.
- *What if the pipeline runs twice?* `replace` + unique index → same result, no duplicate rows.
- *Why not remove outliers?* They are the evidence of tail latency.
