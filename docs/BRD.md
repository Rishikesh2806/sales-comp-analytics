# Business requirements document: sales planning & incentive compensation analytics

| | |
|---|---|
| Business owner | VP Sales (planning), with Sales Operations and Finance (incentive budget) |
| Analyst | Rishikesh |
| Status | Delivered as a portfolio case study on a public dataset |
| Data | Maven Analytics "CRM Sales Opportunities": 8,800 opportunities, 35 reps, 6 managers, 3 regions, Oct 2016 - Dec 2017 |

## 1. Problem statement

Sales leadership sets quarterly quotas and pays commission against them. Today (in this scenario) the team target is
last quarter's bookings plus a stretch, split evenly across reps, and the commission plan is chosen by habit. Nobody can
say whether quotas are fair, what a plan change would cost, or whether next quarter's target is reachable.

**Goal:** give leadership evidence for four planning decisions, each backed by a method that has been tested on past
data it could not see.

## 2. Business questions and how each is answered

| # | Question | Deliverable | Method |
|---|---|---|---|
| BQ1 | How healthy is the pipeline, and what actually drives differences between reps? | Pipeline section of the dashboard; `rep_scorecard.csv` | SQL KPIs; win rates with 95% Wilson intervals; chi-square tests; variance decomposition of rep bookings |
| BQ2 | How should the team target be split into rep quotas? | Quota method comparison; 2018-Q1 quota table | Backtest of 4 methods on Q3-Q4 2017 using only data available on each quarter's first day; paired bootstrap |
| BQ3 | Which commission plan design should we use, and what would it cost? | Plan comparison; Excel comp model | Replay 3 payout curves on backtest attainment: cost of sales, windfalls, payouts to low performers |
| BQ4 | What will next quarter book, and what does that mean for the target and comp spend? | Forecast + decision table | Deal-level win model (backtested on monthly snapshots) feeding a 20,000-draw Monte Carlo |
| BQ5 | Can managers get answers without waiting for an analyst? | GenAI analyst (`qca ask`) | Text-to-SQL with guardrails, scored on 31 test questions |

## 3. Current-state process (as-is)

```mermaid
flowchart LR
    A[Quarter closes] --> B[Finance totals bookings]
    B --> C[Team target = last quarter x 1.05]
    C --> D[Split evenly across reps]
    D --> E[Reps sell]
    E --> F[Commission calculated in spreadsheets]
    F --> G[Disputes about unfair quotas]
    G -.-> C
```

Pain points: quotas ignore each rep's territory and capacity; no forecast check on the target; plan cost is only known
after the quarter; ad-hoc data questions queue behind the analyst.

## 4. Future-state process (to-be)

```mermaid
flowchart LR
    A[Quarter closes] --> H[Data-quality checks + warehouse refresh]
    H --> I[Pipeline forecast + Monte Carlo]
    I --> J{Target vs forecast gap?}
    J -->|large gap| K[Leadership decides target + plan with cost scenarios]
    J -->|small gap| L[Target confirmed]
    K --> M[Quotas by historical share]
    L --> M
    M --> N[Excel comp model shared with Finance]
    N --> E[Reps sell]
    E --> H
    O[Managers ask questions in English] --> P[GenAI analyst: guarded SQL] --> O
```

## 5. Stakeholders

| Stakeholder | Needs | Uses |
|---|---|---|
| VP Sales | Reachable, motivating targets; a plan that pays top performers | Dashboard, findings memo, decision table |
| Sales managers | Fair quotas they can defend to reps; quick answers | Quota table, GenAI analyst |
| Finance | Predictable incentive cost, no surprise windfalls | Excel comp model, cost scenarios |
| Sales Operations | Clean CRM data; a repeatable process | Data-quality report, `qca build/analyze` |
| Reps | Quotas that reflect their book of business | Quota table (via managers) |

## 6. Requirements

### Functional

| ID | Requirement | Priority | Done |
|---|---|---|---|
| FR1 | Load the four CRM tables, check data quality, and publish a list of issues with row counts and the fix applied | Must | `docs/data_quality.md` |
| FR2 | Report bookings, win rate, deal size, cycle time, open pipeline and stale pipeline, defined in one place | Must | `docs/metric_definitions.md`, dashboard |
| FR3 | Test whether win rate differs by product, sector, segment, region, manager or rep, with confidence intervals | Must | Dashboard, `results.json` |
| FR4 | Compare at least three quota-setting methods on held-out quarters without look-ahead | Must | `quota.py`, `tests/test_no_leakage.py` |
| FR5 | Model at least three payout curves (threshold, accelerator, cap) and report cost of sales, windfalls and payouts below threshold | Must | `comp.py` |
| FR6 | Provide an Excel model where Finance can change plan inputs and see payouts recalculate | Must | `outputs/comp_plan_model.xlsx` |
| FR7 | Forecast next-quarter bookings as a range, not a single number, and the probability of hitting target | Must | `forecast.py` |
| FR8 | Export tidy extracts for Tableau | Should | `outputs/tableau/*.csv` |
| FR9 | Answer ad-hoc questions in English, always showing the SQL used | Should | `assistant.py` |
| FR10 | The GenAI analyst must never change data or read files, whatever the question says | Must | `sql_guard.py` + read-only, no-file-access connection; tested |

### Non-functional

| ID | Requirement |
|---|---|
| NFR1 | Reproducible: raw data pinned by sha256; random seeds fixed; one command rebuilds every output |
| NFR2 | No look-ahead: every backtest uses only data available at the decision date; enforced by tests |
| NFR3 | Every assumption that is not data (OTI, stretch, horizon) lives in `config.py` and is stated in outputs |
| NFR4 | Excel and Python calculations must agree; the workbook checks itself row by row |
| NFR5 | Runs locally for free; the GenAI part uses the free Gemini API tier |

## 7. Assumptions

| Assumption | Value | Why | Sensitivity |
|---|---|---|---|
| Annual on-target incentive per rep | $20,000 | Not in the data; gives cost of sales of about 5%, plausible for a commission plan | Payouts scale linearly; the plan comparison does not change |
| Team target stretch | 5% over last quarter | Common planning convention | Higher stretch lowers attainment for every method equally |
| Forecast horizon | 90 days | One quarter | |
| Stale deal | Open longer than the 95th percentile of won-deal cycle (116 days) | Data-driven, not a fixed rule | |
| Q1 2017 | History only, never scored | Dataset starts in Oct 2016, so Q1 is a ramp-up quarter | Including Q2 in scoring would flatter no method: the Q2 team target is 2.6x too low for everyone |

## 8. Out of scope

Territory design (no geography below region), rep-level capacity or tenure (not in data), clawbacks and SPIFFs, multi-year
trends (one year of data), and real payroll integration.

## 9. Acceptance criteria

* Every figure in `docs/findings.md` is produced by `qca analyze` from the pinned data.
* `pytest` passes, including the look-ahead tests.
* The Excel workbook shows 0 rows where Excel differs from Python with default inputs (verified in Excel).
* The GenAI eval reports answer accuracy, correct declines, and attacks contained, and the warehouse row count is unchanged.
