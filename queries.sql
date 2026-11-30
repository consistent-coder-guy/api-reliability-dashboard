-- Exp 11: SQL insight queries. Run in pgAdmin / psql (PostgreSQL syntax).
-- Tables: requests_clean, endpoints, deployments, pipeline_audit

-- Q1. Error rate and availability per endpoint
SELECT r.endpoint_key,
       COUNT(*)                                              AS requests,
       SUM(CASE WHEN r.status_code >= 500 THEN 1 ELSE 0 END) AS errors,
       ROUND(100.0 * SUM(CASE WHEN r.status_code >= 500 THEN 1 ELSE 0 END) / COUNT(*), 2) AS error_rate_pct
FROM requests_clean r
GROUP BY r.endpoint_key
ORDER BY error_rate_pct DESC;

-- Q2. Latency percentiles per endpoint (PostgreSQL only)
SELECT endpoint_key,
       percentile_cont(0.50) WITHIN GROUP (ORDER BY latency_ms) AS p50_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms,
       percentile_cont(0.99) WITHIN GROUP (ORDER BY latency_ms) AS p99_ms
FROM requests_clean
WHERE latency_ms IS NOT NULL
GROUP BY endpoint_key;

-- Q3. Error budget consumed per endpoint (JOIN with SLO targets)
SELECT e.endpoint_key, e.slo_availability,
       COUNT(*) AS requests,
       SUM(CASE WHEN r.status_code >= 500 THEN 1 ELSE 0 END) AS errors,
       ROUND((100.0 * SUM(CASE WHEN r.status_code >= 500 THEN 1 ELSE 0 END)
             / (COUNT(*) * (1 - e.slo_availability / 100.0)))::numeric, 1) AS budget_consumed_pct
FROM requests_clean r
JOIN endpoints e ON e.endpoint_key = r.endpoint_key
GROUP BY e.endpoint_key, e.slo_availability
ORDER BY budget_consumed_pct DESC;

-- Q4. Pre/post deployment p95 for deployment D-102 (6-hour windows) (PostgreSQL)
SELECT r.endpoint_key,
       CASE WHEN r."timestamp" < d.deployed_at THEN 'before' ELSE 'after' END AS time_window,
       COUNT(*) AS requests,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY r.latency_ms) AS p95_ms,
       ROUND(100.0 * AVG(CASE WHEN r.status_code >= 500 THEN 1 ELSE 0 END), 2) AS error_rate_pct
FROM requests_clean r
JOIN endpoints e   ON e.endpoint_key = r.endpoint_key
JOIN deployments d ON d.service = e.service AND d.deployment_id = 'D-102'
WHERE r."timestamp" >= d.deployed_at - INTERVAL '6 hours'
  AND r."timestamp" <  d.deployed_at + INTERVAL '6 hours'
GROUP BY r.endpoint_key, time_window
ORDER BY r.endpoint_key, time_window;

-- Q5. Evidence: 10 slowest requests of an endpoint
SELECT request_id, "timestamp", status_code, latency_ms
FROM requests_clean
WHERE endpoint_key = 'POST /api/v1/orders'
ORDER BY latency_ms DESC NULLS LAST
LIMIT 10;
