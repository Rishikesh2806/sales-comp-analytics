# Findings memo: 2018-Q1 sales planning

**To:** VP Sales, Finance · **From:** Sales planning analytics · **Data:** CRM extract to 31 Dec 2017 (public sample dataset)

## Summary

1. **The 2018-Q1 target is out of reach as planned.** The usual rule (last quarter + 5%) sets $2.94M. The forecast is
   $1.58M (80% range $1.47M-$1.70M), and none of the 20,000 simulated quarters reached the target. The cause is
   pipeline creation: new deals fell from 2,770 in Q3 to 1,165 in Q4 (-58%), and Q4 bookings hid it because they were
   fed by Q3's pipeline. **First action: Sales Ops should confirm that the Nov-Dec CRM entries are complete.** If they
   are, this is the most important number in the memo.
2. **88% of the open pipeline is stale.** $3.42M of the $3.89M in Engaging is older than 116 days; 95% of won deals
   closed before that age, and none took longer than 138. The pipeline on paper ($4.97M including Prospecting) overstates
   what is realistically closable. The forecast model expects about $52K of it to close next quarter.
3. **Set quotas by each rep's share of the last two quarters, not evenly.** In the Q3-Q4 backtest this cut quota error
   from 42% to 24% (95% CI for the improvement: 6 to 29 points), and cut the share of reps below 50% attainment from
   18% to 5%. Adding open pipeline to the formula gave no measurable gain, so the simpler method is recommended.
4. **Use the capped plan:** a 50% threshold, 1x to quota, 1.5x from 100-150%, 0.5x above, capped at 2x OTI. In the
   backtest it cost 4.9% of bookings, against 5.1% for an uncapped 2x accelerator, with no windfalls and nothing paid
   below 50%. The windfall risk mostly comes from bad quotas: with equal quotas, the uncapped plan paid one rep 5.9x
   their target incentive.
5. **Win rate is not the lever.** It is 63% across every product, sector, segment, region, manager and rep; none of the
   differences are statistically significant. The top rep books 9.3x the bottom rep, and that gap is about 61% deal
   volume and 40% deal size, with almost nothing from win rate. Coaching should target pipeline creation and product
   mix, not closing.

## The decision for leadership

If the forecast holds, the target and the plan interact:

| Option | Target | Reps below 50% (paid nothing) | Incentive cost (median) | Cost of sales | Chance of going over the incentive budget |
|---|---|---|---|---|---|
| Keep last quarter + 5% | $2.94M | 14 of 30 | $57K | 3.6% | 0% |
| Keep it, and new business comes in 25% lower | $2.94M | 22 of 30 | $26K | 2.2% | 0% |
| Reset target to the forecast median | $1.58M | 3 of 30 | $152K | 9.6% | 57% |

Keeping the target "saves" incentive cost by paying half the team nothing, which is a retention risk that does not
show up in the cost column. Resetting it keeps reps whole, but incentive cost per dollar booked roughly doubles
because revenue itself is lower. A middle path (for example, a target between the two, plus a pipeline-creation
SPIFF) is a judgement for Sales and Finance together. This analysis sizes the options; it should not make the call.

## Evidence

### Data quality (full list: `docs/data_quality.md`)
1,480 deals (17% of all opportunities) referenced a product name ("GTXPro") missing from the price list, so they
would have had no list price and dropped out of every pipeline value. Fixed by mapping. Also fixed: 12 misspelled sectors and 1 country. Left as-is and flagged: 1,425 open deals with
no account (68% of the open pipeline cannot be reported by sector) and 5 reps with no opportunities.

### Pipeline
| KPI | Value |
|---|---|
| 2017 bookings | $10.01M from 4,238 won deals |
| Win rate | 63.2% |
| Average won deal | $2,361 |
| Median won-deal cycle | 57 days |
| Won deals sold below list price | 50.3% (average realization 99.6%; no rep discounts significantly more, p = 0.47) |

Win-rate tests (chi-square, 5% level): product p = 0.37, sector p = 0.97, segment p = 0.38, region p = 0.60,
manager p = 0.79, rep p = 0.26. None is significant; all effect sizes (Cramér's V) are below 0.08.

### Quota methods (Q3-Q4 2017, 60 rep-quarters, no look-ahead)
| Method | Quota error (WAPE) | Reps at or above 100% | Reps below 50% |
|---|---|---|---|
| Blend (50% history, 50% pipeline) | 24.2% | 33% | 3% |
| **Historical share (recommended)** | 24.4% | 33% | 5% |
| Open-pipeline share | 31.7% | 37% | 7% |
| Equal split | 42.0% | 33% | 18% |

Blend vs history: -0.2 points, 95% CI -3.9 to +3.1, so no detectable difference; history wins on simplicity and
explainability to reps. The team as a whole reached 92% (Q3) and 89% (Q4) of target, because bookings eased while the
target added 5%.

### Comp plans (historical-share quotas, Q3-Q4 2017)
| Plan | Cost of sales | Paid vs budget | Largest payout | Payouts over 2x | Paid below 50% |
|---|---|---|---|---|---|
| Linear, uncapped | 4.8% | 92% | 1.70x | 0 | 3 |
| Threshold + 2x accelerator | 5.1% | 98% | 2.40x | 2 | 0 |
| **Capped (recommended)** | 4.9% | 94% | 1.85x | 0 | 0 |

### Forecast model selection (4 monthly snapshots, Jul-Oct 2017)
| Model (trained on the latest finished month) | AUC | Brier | Error on forecast won value |
|---|---|---|---|
| Flat rate (what a stage-weighted pipeline does) | 0.50 | 0.216 | 53% |
| **Win rate by deal age (selected)** | **0.76** | **0.174** | **27%** |
| Logistic regression | 0.70 | 0.192 | 35% |
| Gradient boosting | 0.69 | 0.209 | 42% |

Training on all past months was worse for every model (for example, the age model's error rose from 27% to 47%),
because conversion by deal age shifts from month to month in this data. The simplest model won, and it still
over-forecast in all four test months, so the Monte Carlo multiplies the pipeline part by the actual/forecast ratios
seen in the backtest. Only 3 training windows were tried, to limit overfitting the choice to the test months.

## Limitations

* One year of data from a public sample dataset; the patterns are real for this data, not for any company.
* OTI ($20K/year) and the 5% stretch are assumptions. Changing OTI rescales every cost but not the comparisons.
* The backtest has 60 rep-quarters; the confidence intervals above are wide for that reason.
* New-business deals are simulated per rep from their own 2017 history; a market shift would not be captured.
* Account, sector and segment are deliberately not forecast features: closed deals always have an account and open
  ones mostly do not, so "account known" would leak the outcome.
