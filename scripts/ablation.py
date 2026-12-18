"""How much of the score comes from the mule-chain and PaySim-quirk features?

Retrains the same model with groups of features removed and reports test
PR-AUC and precision@100. Writes reports/ablation.json.
"""
import json
import sys
from pathlib import Path

import duckdb
import numpy as np
import xgboost as xgb

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from fraudtriage.features import FEATURES  # noqa: E402
from fraudtriage.metrics import report  # noqa: E402
from fraudtriage.train import PARAMS, TRAIN_END, VALID_END, load  # noqa: E402

DROP = {
    "all features": [],
    "no mule-chain features": ["cashout_matches_inbound", "log_orig_inbound_transfer_3h"],
    "no PaySim balance quirks": ["dest_zero_balances", "dest_balance_gap", "orig_balance_gap"],
    "no history features at all": ["cashout_matches_inbound", "log_orig_inbound_transfer_3h",
                                   "orig_txn_count_24h", "dest_inbound_count_24h"],
}

with duckdb.connect(str(ROOT / "data" / "fraud.duckdb"), read_only=True) as con:
    df = load(con)
tr, va, te = df[df.step <= TRAIN_END], df[(df.step > TRAIN_END) & (df.step <= VALID_END)], df[df.step > VALID_END]
pos = tr.is_fraud.sum()
params = dict(PARAMS, scale_pos_weight=float(np.sqrt((len(tr) - pos) / pos)))

out = {}
for name, drop in DROP.items():
    cols = [c for c in FEATURES if c not in drop]
    b = xgb.train(params, xgb.DMatrix(tr[cols], label=tr.is_fraud), 600,
                  evals=[(xgb.DMatrix(va[cols], label=va.is_fraud), "v")],
                  early_stopping_rounds=40, verbose_eval=False)
    s = b.predict(xgb.DMatrix(te[cols]), iteration_range=(0, b.best_iteration + 1))
    r = report(te.is_fraud, s)
    out[name] = {"pr_auc": round(r["pr_auc"], 3), "precision@100": r["precision@100"], "recall@500": round(r["recall@500"], 3)}
    print(name, out[name])
(ROOT / "reports" / "ablation.json").write_text(json.dumps(out, indent=2))
