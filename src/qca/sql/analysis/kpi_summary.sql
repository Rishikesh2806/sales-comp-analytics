-- Headline KPIs for the year. Win rate = won / (won + lost): open deals are not counted as losses.
SELECT
    sum(close_value) FILTER (WHERE is_won)                                    AS bookings,
    count(*) FILTER (WHERE is_won)                                            AS won_deals,
    count(*) FILTER (WHERE deal_stage = 'Lost')                               AS lost_deals,
    count(*) FILTER (WHERE is_won) / count(*) FILTER (WHERE is_closed)        AS win_rate,
    avg(close_value) FILTER (WHERE is_won)                                    AS avg_won_deal,
    median(cycle_days) FILTER (WHERE is_won)                                  AS median_won_cycle_days,
    sum(deal_value) FILTER (WHERE NOT is_closed)                              AS open_pipeline_value,
    count(*) FILTER (WHERE NOT is_closed)                                     AS open_deals,
    avg(price_realization)                                                    AS avg_price_realization
FROM fact_opportunity;
