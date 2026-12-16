SELECT
    r.rep,
    r.manager,
    r.region,
    sum(f.close_value) FILTER (WHERE f.is_won)                         AS bookings,
    count(*) FILTER (WHERE f.is_won)                                   AS won,
    count(*) FILTER (WHERE f.is_won) / nullif(count(*) FILTER (WHERE f.is_closed), 0) AS win_rate,
    avg(f.close_value) FILTER (WHERE f.is_won)                         AS avg_deal,
    avg(f.price_realization)                                           AS price_realization,
    median(f.cycle_days) FILTER (WHERE f.is_won)                       AS median_cycle_days,
    sum(f.deal_value) FILTER (WHERE f.deal_stage = 'Engaging')         AS open_engaging_value
FROM dim_rep r
JOIN fact_opportunity f USING (rep)
GROUP BY ALL
ORDER BY bookings DESC;
