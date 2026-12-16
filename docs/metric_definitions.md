# Metric definitions

One definition per metric, used everywhere: SQL files, dashboard, Excel and the GenAI analyst's prompt.

| Metric | Definition | Notes |
|---|---|---|
| Bookings | `SUM(close_value)` over Won deals, by close date | Lost deals carry `close_value = 0` in the source |
| Won deals | Count of `deal_stage = 'Won'` | |
| Win rate | Won / (Won + Lost) | Open deals are excluded, not counted as losses |
| Average deal size | `AVG(close_value)` over Won deals | |
| Sales cycle | `close_date - engage_date` in days, Won deals | Median is reported; the distribution is skewed |
| Price realization | `close_value / list_price`, Won deals | Below 1 = sold under list price |
| Open pipeline | Deals in Prospecting or Engaging, at list price | No close value exists for open deals |
| Open age | Days from `engage_date` to 31 Dec 2017, Engaging deals | Prospecting deals have no engage date |
| Stale deal | Engaging deal with open age above the 95th percentile of won-deal cycle (116 days) | 95% of won deals had closed by then |
| Quota attainment | Actual bookings in the quarter / quota | |
| WAPE (quota error) | `SUM(|quota - actual|) / SUM(actual)` across rep-quarters | Weighted, so a $1M rep counts more than a $50K rep |
| On-target incentive (OTI) | Incentive paid at exactly 100% attainment | $20,000/year assumed, paid quarterly ($5,000) |
| Payout multiple | Payout / quarterly OTI | 1.0 at 100% attainment in every plan |
| Cost of sales (incentive) | Total incentive paid / bookings | |
| Windfall | Payout above 2x OTI | Usually a sign the quota was set too low |
| Win probability | P(deal is Won within 90 days of the snapshot date) | |
| Brier score | Mean squared error of win probabilities | Lower is better; 0.25 = coin flip at 50% |
| Value MAPE | Mean of `|forecast won value - actual won value| / actual`, across snapshot dates | The forecast's business-level error |
