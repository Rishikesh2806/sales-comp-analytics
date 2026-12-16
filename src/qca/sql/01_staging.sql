-- Raw CSVs loaded as-is (all text), so data-quality checks see exactly what the source had.
CREATE OR REPLACE TABLE raw_accounts AS SELECT * FROM read_csv('{raw}/accounts.csv', all_varchar = true, header = true);
CREATE OR REPLACE TABLE raw_products AS SELECT * FROM read_csv('{raw}/products.csv', all_varchar = true, header = true);
CREATE OR REPLACE TABLE raw_sales_teams AS SELECT * FROM read_csv('{raw}/sales_teams.csv', all_varchar = true, header = true);
CREATE OR REPLACE TABLE raw_pipeline AS SELECT * FROM read_csv('{raw}/sales_pipeline.csv', all_varchar = true, header = true);
