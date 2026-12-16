-- Cleaned star schema. Every fix here is listed (with row counts) in docs/data_quality.md.

-- Fixes for values that do not match the reference tables.
CREATE OR REPLACE TABLE map_product_name AS
SELECT * FROM (VALUES ('GTXPro', 'GTX Pro')) t(raw_name, clean_name);

CREATE OR REPLACE TABLE map_sector AS
SELECT * FROM (VALUES ('technolgy', 'technology')) t(raw_value, clean_value);

CREATE OR REPLACE TABLE map_country AS
SELECT * FROM (VALUES ('Philipines', 'Philippines')) t(raw_value, clean_value);

CREATE OR REPLACE TABLE dim_product AS
SELECT
    product,
    series,
    CAST(sales_price AS DOUBLE) AS list_price
FROM raw_products;

CREATE OR REPLACE TABLE dim_account AS
SELECT
    a.account,
    COALESCE(ms.clean_value, a.sector)          AS sector,
    CAST(a.year_established AS INTEGER)         AS year_established,
    CAST(a.revenue AS DOUBLE)                   AS revenue_musd,
    CAST(a.employees AS INTEGER)                AS employees,
    COALESCE(mc.clean_value, a.office_location) AS office_location,
    NULLIF(a.subsidiary_of, '')                 AS subsidiary_of,
    CASE
        WHEN CAST(a.revenue AS DOUBLE) >= 5000 THEN 'Enterprise'
        WHEN CAST(a.revenue AS DOUBLE) >= 1000 THEN 'Mid-market'
        ELSE 'SMB'
    END                                         AS segment
FROM raw_accounts a
LEFT JOIN map_sector ms ON ms.raw_value = a.sector
LEFT JOIN map_country mc ON mc.raw_value = a.office_location;

CREATE OR REPLACE TABLE dim_rep AS
SELECT
    t.sales_agent AS rep,
    t.manager,
    t.regional_office AS region,
    EXISTS (SELECT 1 FROM raw_pipeline p WHERE p.sales_agent = t.sales_agent) AS has_opportunities
FROM raw_sales_teams t;

CREATE OR REPLACE TABLE fact_opportunity AS
WITH p AS (
    SELECT
        opportunity_id,
        sales_agent                                   AS rep,
        COALESCE(mp.clean_name, r.product)            AS product,
        NULLIF(r.account, '')                         AS account,
        deal_stage,
        TRY_CAST(engage_date AS DATE)                 AS engage_date,
        TRY_CAST(close_date AS DATE)                  AS close_date,
        TRY_CAST(close_value AS DOUBLE)               AS close_value
    FROM raw_pipeline r
    LEFT JOIN map_product_name mp ON mp.raw_name = r.product
)
SELECT
    p.*,
    d.series,
    d.list_price,
    deal_stage IN ('Won', 'Lost')                     AS is_closed,
    deal_stage = 'Won'                                AS is_won,
    -- Booked revenue only exists for won deals; for open and lost deals we use list price
    -- as the best estimate of what the deal is (or was) worth.
    CASE WHEN deal_stage = 'Won' THEN close_value ELSE d.list_price END AS deal_value,
    CASE WHEN deal_stage = 'Won' THEN close_value / d.list_price END   AS price_realization,
    CASE WHEN is_closed THEN date_diff('day', engage_date, close_date) END AS cycle_days,
    CASE WHEN deal_stage = 'Engaging'
         THEN date_diff('day', engage_date, DATE '{as_of}') END        AS open_age_days,
    CASE WHEN is_closed THEN strftime(close_date, '%Y') || '-Q' || quarter(close_date) END AS close_quarter
FROM p
LEFT JOIN dim_product d USING (product);
