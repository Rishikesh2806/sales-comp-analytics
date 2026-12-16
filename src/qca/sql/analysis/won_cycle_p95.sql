SELECT quantile_cont(cycle_days, 0.95) AS p95, max(cycle_days) AS max_days
FROM fact_opportunity
WHERE is_won;
