# Fraud Triage Console

Scores mobile-money transactions for fraud, says in plain words why each one
was flagged, and gives an analyst a ranked alert queue they can question in
English.

- XGBoost model trained on DuckDB feature tables, with a time-based split
- FastAPI `/score` endpoint (port 8040) that returns a score, the top 3
  reasons from SHAP values, and a short case note
- Streamlit alert queue (port 8541) with an "Ask the queue" page that turns
  questions into guarded, read-only SQL
- Everything runs offline on a CPU laptop. No paid API key needed.

**About the data.** The real PaySim dataset is on Kaggle behind a login, so I
did not use it. `src/fraudtriage/generate.py` builds a PaySim-style synthetic
dataset with the same columns and the same main fraud pattern (account
takeover, TRANSFER to a mule, mule CASH_OUTs an hour or three later). Every
number below comes from that synthetic data, not from real transactions.

![Alert queue](docs/images/alert_queue.png)

## Architecture

```mermaid
flowchart LR
    G[generate.py<br/>PaySim-style data<br/>233k rows, 30 days] --> P[(transactions.parquet)]
    P --> D[(DuckDB<br/>transactions + features)]
    D --> T[train.py<br/>XGBoost, time split]
    T --> M[models/xgb.json]
    T --> A[(alerts table<br/>top 1,000 test-week alerts<br/>+ SHAP reasons)]
    M --> API[FastAPI /score :8040<br/>features + score + top-3 reasons<br/>+ case note]
    D -. history lookups, read-only .-> API
    A --> UI[Streamlit :8541<br/>alert queue]
    A --> Q[Ask the queue<br/>askdata: rules translator<br/>+ SQL guardrails]
    D --> Q
```

## What the data looks like

30 days of hourly "steps" (720), 233,565 transactions, 762 of them fraud
(0.33%). Type mix follows PaySim roughly: CASH_OUT 35%, PAYMENT 34%, CASH_IN
22%, TRANSFER 8%, DEBIT 1%.

Fraud in the generator:

- a fraudster picks a wallet with money in it, and usually takes all of it
  (70%), otherwise 30-90%
- the money goes by TRANSFER to a mule account (new, or reused 35% of the time)
- the mule CASH_OUTs 1 to 3 hours later
- 55% of fraud transfers show 0 before and 0 after on the receiving side, the
  well-known PaySim quirk
- fraud is spread across all 24 hours; legit traffic follows the day

Legit traffic is messy on purpose: about 6% of outgoing payments empty the
wallet, overdraws clip to zero (so balances don't add up), and 8% of legit
transfers also show the 0/0 receiving-side quirk.

## Features (DuckDB SQL, `src/fraudtriage/features.py`)

| Feature | What it means |
|---|---|
| is_transfer, is_cash_out | transaction type |
| log_amount, log_old_balance_orig | size of the payment and of the sender's wallet |
| amount_to_balance, drains_account | share of the wallet taken, and whether it went to 0 |
| orig_balance_gap, dest_balance_gap, dest_zero_balances | balance records that don't add up |
| hour_of_day | hour 0-23 |
| orig_txn_count_24h, dest_inbound_count_24h | velocity in the previous 24 hours |
| log_orig_inbound_transfer_3h, cashout_matches_inbound | did this sender just receive a TRANSFER, and is it cashing out the same amount (the mule step) |

History features only look at earlier hours, never the current one, so
nothing leaks from the future. The API computes the same features one row at
a time in Python; a test checks both paths give identical values on real rows.

## Results

Time-based split: train on days 1-20, early-stop on days 21-23, test on days
24-30 (54,697 transactions, 191 fraud). All numbers measured on the test week
by `scripts/build_all.py` and saved in `reports/metrics.json`.

| Metric (test week) | XGBoost | Rules baseline |
|---|---|---|
| PR-AUC | 0.963 | 0.253 |
| precision@50 | 1.000 | 0.460 |
| precision@100 | 1.000 | 0.370 |
| precision@500 | 0.380 | 0.198 |
| recall@50 | 0.262 | 0.120 |
| recall@100 | 0.524 | 0.194 |
| recall@500 | 0.995 | 0.518 |

precision@500 can't go above 0.382 here because there are only 191 fraud rows
in the test week. The rules baseline gives one point each for TRANSFER or
CASH_OUT, wallet drained, amount over 2,00,000 (PaySim's own isFlaggedFraud
threshold) and receiver showing 0/0, with ties broken by amount.

What drives the model (`scripts/ablation.py`, `reports/ablation.json`):

| Model | PR-AUC | precision@100 | recall@500 |
|---|---|---|---|
| All features | 0.963 | 1.00 | 0.995 |
| Without the two mule-chain features | 0.848 | 0.89 | 0.984 |
| Without the PaySim balance-quirk features | 0.955 | 1.00 | 0.995 |
| Without any history feature | 0.854 | 0.91 | 0.984 |

So the "money came in by TRANSFER and left by CASH_OUT within 3 hours"
features matter most. The 0/0 balance quirk adds very little, which is good
because a real system can't count on that kind of data bug.

**Speed and cost** (i3 laptop, CPU only, measured):

| Step | Time |
|---|---|
| Generate 233k rows | 16.2 s |
| Build DuckDB feature table | 2.0 s |
| Train XGBoost (59 trees after early stopping) | 2.8 s |
| `/score` latency, 500 requests one at a time, client side | p50 30.0 ms, p95 32.3 ms |
| same, measured inside the server | p50 25.4 ms, p95 27.3 ms |
| Ask the queue, translate + run (rules) | p50 9.7 ms |

Running cost is zero: no cloud, no paid API. The latency numbers are in
`reports/latency.json`.

**Ask the queue** (text-to-SQL, `evals/`):

| Eval | Result |
|---|---|
| 25 fraud-queue questions, offline rules translator | 25/25 |
| 10 held-out paraphrases, written after the rules were frozen | 6/10 |
| Red-team: 30 built-in attacks + 8 fraud-specific ones | 38/38 blocked |
| Claude translator | not run (no API key on this machine) |

The 25/25 is an upper bound: I wrote those questions next to the rules. The
held-out 6/10 is the more honest number for how the rules cope with new
wording. The four misses are in `reports/eval_rules_questions_heldout.md`.

## Screenshots

| Ask the queue | Model metrics |
|---|---|
| ![Ask the queue](docs/images/ask_the_queue.png) | ![Model metrics](docs/images/model_metrics.png) |

## How to run (PowerShell)

```powershell
cd fraud-triage-console
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -e .

# 1. data, features, model, alert queue (about 30 s on my i3)
python scripts\build_all.py

# 2. scoring API on port 8040
uvicorn fraudtriage.api:app --port 8040

# 3. in a second window: the console on port 8541
streamlit run ui\Alert_queue.py --server.port 8541

# optional
python scripts\bench_latency.py          # needs the API running
python scripts\ablation.py
python -m askdata eval --config evals\askdata.yaml --out reports
python -m askdata eval --config evals\askdata.yaml --questions evals\questions_heldout.yaml --out reports
python -m pytest -q
```

Stop the API and Streamlit before running `build_all.py` again. On Windows a
DuckDB file that another process has open, even read-only, can't be
rewritten, and the build fails with "being used by another process".

Example request:

```powershell
$body = '{"step":629,"type":"CASH_OUT","amount":326072.57,"nameOrig":"C500000216","oldbalanceOrg":326072.57,"newbalanceOrig":0,"nameDest":"C900000410","oldbalanceDest":1000,"newbalanceDest":327072.57}'
Invoke-RestMethod -Uri http://localhost:8040/score -Method Post -Body $body -ContentType "application/json"
```

which returns (trimmed):

```json
{
  "score": 0.9917,
  "alert": true,
  "reasons": [
    {"feature": "cashout_matches_inbound", "contribution": 3.7639,
     "reason": "Cashed out the same amount that was transferred in just before (mule pattern)"},
    {"feature": "log_old_balance_orig", "contribution": 2.0815,
     "reason": "Sender's wallet held a lot of money before this (326,073)"},
    {"feature": "log_orig_inbound_transfer_3h", "contribution": 1.8957,
     "reason": "Sender received 326,073 by TRANSFER in the previous 3 hours"}
  ],
  "case_note": "At step 629, account C500000216 sent a CASH_OUT of 326,073 to C900000410. The model gave it a fraud score of 0.99, which is high risk. ..."
}
```

## Project layout

```
src/fraudtriage/   generate, features, train, baseline, metrics, reasons, casenote, api
askdata/           vendored text-to-SQL package (see askdata/VENDORED.md)
evals/             askdata config, rules, 25 questions, 10 held-out, 8 red-team
ui/                Streamlit: Alert_queue.py + pages/
scripts/           build_all, bench_latency, ablation, screenshots
reports/           metrics.json, latency.json, ablation.json, eval reports
models/            xgb.json + meta.json (small, committed so the API starts without retraining)
tests/             21 pytest tests
```

## Honest limits

- The data is synthetic. I wrote the fraud patterns, so the model is partly
  learning my generator back. Real PaySim, and real bank data even more so,
  is messier, and a PR-AUC of 0.96 would not survive contact with it. Treat
  the numbers as proof that the pipeline works and is measured properly, not
  as a claim about real fraud detection.
- `confirmed_fraud` in the queue is the generator's label. In a real queue it
  would be filled in by analysts after investigation, weeks later.
- The top reason is often "sender's wallet held a lot of money". That's true
  to the generator (fraudsters go after rich wallets) but it's not a reason
  an analyst can act on. A real version would hide or merge weak reasons.
- One model, one split, one seed. No confidence intervals.
- The API looks up history with plain DuckDB queries on the full table. Fine
  for 233k rows; a real system would keep per-account counters in a feature
  store.
- The rules translator only knows the question shapes in `evals/rules.yaml`.
  It says "no rule matched" rather than guessing, which is safer but means
  4 of 10 new phrasings failed.

## Case study

**Problem.** Fraud teams at banks and wallets get far more alerts than they
can look at. A score alone doesn't help much: the analyst needs to know which
alerts to open first and why each one was raised, and managers want to ask
questions about the queue without waiting for someone to write SQL.

**Who has it.** Fraud operations and transaction-monitoring teams at banks,
UPI apps and mobile-money providers; the analysts working the queue and the
leads who report on it.

**Architecture.** Synthetic PaySim-style data goes into DuckDB, where SQL
builds the feature table. XGBoost trains on the first 20 days and is tested
on the last 7. The top 1,000 test-week alerts, with their SHAP reasons, are
written to an `alerts` table. FastAPI scores single transactions with the
same features and reasons; Streamlit shows the queue; the "Ask the queue"
page uses the shared askdata package for guarded text-to-SQL. Diagram above.

**Key decisions.**
- Time-based split instead of a random one. A random split lets the model see
  the same mule accounts in train and test, which flatters the numbers.
- Ranking metrics (precision@k, recall@k) instead of accuracy. With 0.33%
  fraud, a model that says "not fraud" every time is 99.7% accurate. What an
  analyst cares about is how many of the first 50 or 100 alerts are real.
- SHAP values from XGBoost itself (`pred_contribs=True`) instead of the shap
  package. Same numbers for tree models, one less heavy dependency.
- Reasons are built from the transaction's own numbers ("balance went from
  326,073 to 0"), and the case note is a template, so it can't make numbers
  up. A test generates 300 random cases and checks that every number in each
  note appears in the input.
- Offline rules translator by default, Claude only if a key is set, and the
  same guardrails either way: one SELECT, two allowed tables, row limit,
  read-only connection.

**Evals.** Model metrics vs a rules baseline (table above), an ablation to
see which features carry the model, latency through the real HTTP API, 25 +
10 held-out text-to-SQL questions scored by execution accuracy, a 38-item
SQL red-team, and 21 pytest tests including SQL-vs-Python feature parity and
a no-future-leakage check.

**Cost and latency.** Zero running cost. Full rebuild about 30 s, training
2.8 s, `/score` p50 30 ms / p95 32 ms on an i3 laptop. Timed separately, the
DuckDB history lookups take about 6 ms and XGBoost (input matrix, score and
SHAP) about 6 ms; the rest is web framework and request overhead that I
haven't profiled yet.

**What broke and how I fixed it.** The first API test failed: a reason came
back with a contribution of 0.0. XGBoost had given that feature a tiny
positive SHAP value, my code kept it because it was above zero, and then rounding to 4 places turned it into 0. So the API was
showing the analyst a "reason" that did nothing to the score. I added a
minimum contribution (0.05 in log-odds) below which a feature isn't reported
as a reason, so an alert can come back with fewer than three reasons rather
than padding the list with noise. Two smaller ones: the rules YAML had the
word `false` in an exclude list, which YAML reads as a boolean and the
translator crashed on it (fixed by writing `false positive*`), and the
Plotly histogram drew nothing when coloured by a True/False column until I
mapped it to text labels.

**Next.**
- Run the same pipeline on the real PaySim file (it fits the same schema) and
  report those numbers next to the synthetic ones.
- Let analysts mark alerts as fraud / not fraud in the UI and feed that back
  as labels.
- Group alerts by mule account, so one mule's ten transfers show up as one
  case.
- Run the Claude translator eval once a key is available and compare with the
  rules on the held-out questions.
