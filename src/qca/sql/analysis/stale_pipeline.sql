-- An open deal is "stale" when it has been in Engaging longer than {stale_days} days,
-- the 95th percentile of the cycle length of deals that were actually won.
SELECT
    open_age_days > {stale_days}                 AS is_stale,
    count(*)                                     AS deals,
    sum(deal_value)                              AS value,
    min(engage_date)                             AS oldest_engage_date
FROM fact_opportunity
WHERE deal_stage = 'Engaging'
GROUP BY 1
ORDER BY 1;
