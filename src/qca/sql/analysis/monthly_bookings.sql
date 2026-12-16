SELECT
    date_trunc('month', close_date)            AS month,
    sum(close_value) FILTER (WHERE is_won)     AS bookings,
    count(*) FILTER (WHERE is_won)             AS won,
    count(*) FILTER (WHERE NOT is_won)         AS lost
FROM fact_opportunity
WHERE is_closed
GROUP BY 1
ORDER BY 1;
