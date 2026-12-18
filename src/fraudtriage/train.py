"""Train the XGBoost scorer with a time-based split and build the alert queue.

Split (one step = one hour):
  train       steps   1-480  (days 1-20)
  validation  steps 481-552  (days 21-23, used only for early stopping)
  test        steps 553-720  (days 24-30, never seen during training)

Writes models/xgb.json, reports/metrics.json and an `alerts` table in the
DuckDB file with the top-scored test transactions and their reasons.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import xgboost as xgb

from .baseline import rule_score
from .features import FEATURES
from .metrics import report
from .reasons import top_reasons

TRAIN_END, VALID_END = 480, 552
QUEUE_SIZE = 1000

PARAMS = {
    "objective": "binary:logistic",
    "eval_metric": "aucpr",
    "tree_method": "hist",
    "max_depth": 5,
    "eta": 0.08,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "min_child_weight": 2,
    "nthread": 4,
    "seed": 7,
}


def load(con) -> pd.DataFrame:
    return con.execute(
        "SELECT f.*, t.amount, t.oldbalanceOrg, t.newbalanceOrig, t.type, t.nameOrig, t.nameDest, "
        "t.oldbalanceDest, t.newbalanceDest FROM features f JOIN transactions t USING (txn_id) "
        "ORDER BY txn_id"
    ).df()


def run(db_path: str = "data/fraud.duckdb", model_dir: str = "models", report_dir: str = "reports") -> dict:
    con = duckdb.connect(db_path)
    df = load(con)
    tr = df[df.step <= TRAIN_END]
    va = df[(df.step > TRAIN_END) & (df.step <= VALID_END)]
    te = df[df.step > VALID_END].reset_index(drop=True)

    pos = tr.is_fraud.sum()
    params = dict(PARAMS, scale_pos_weight=float(np.sqrt((len(tr) - pos) / max(pos, 1))))
    dtr = xgb.DMatrix(tr[FEATURES], label=tr.is_fraud, feature_names=FEATURES)
    dva = xgb.DMatrix(va[FEATURES], label=va.is_fraud, feature_names=FEATURES)
    dte = xgb.DMatrix(te[FEATURES], feature_names=FEATURES)

    t0 = time.perf_counter()
    booster = xgb.train(params, dtr, num_boost_round=600, evals=[(dva, "valid")],
                        early_stopping_rounds=40, verbose_eval=False)
    train_secs = time.perf_counter() - t0

    best = booster.best_iteration + 1
    te_score = booster.predict(dte, iteration_range=(0, best))
    rules = rule_score(te, te.amount).to_numpy()

    metrics = {
        "split": {
            "train_rows": len(tr), "train_fraud": int(tr.is_fraud.sum()),
            "valid_rows": len(va), "valid_fraud": int(va.is_fraud.sum()),
            "test_rows": len(te), "test_fraud": int(te.is_fraud.sum()),
        },
        "train_seconds": round(train_secs, 2),
        "best_iteration": best,
        "model": report(te.is_fraud, te_score),
        "rules_baseline": report(te.is_fraud, rules),
    }

    Path(model_dir).mkdir(exist_ok=True)
    booster.save_model(f"{model_dir}/xgb.json")
    Path(f"{model_dir}/meta.json").write_text(json.dumps({"features": FEATURES, "best_iteration": best}, indent=2))

    # Alert queue: top test transactions by score, with their top-3 reasons.
    te["score"] = te_score
    top = te.sort_values("score", ascending=False).head(QUEUE_SIZE).reset_index(drop=True)
    contribs = booster.predict(xgb.DMatrix(top[FEATURES], feature_names=FEATURES),
                               pred_contribs=True, iteration_range=(0, best))
    recs = []
    for i, row in top.iterrows():
        c = dict(zip(FEATURES, contribs[i, :-1]))
        rs = top_reasons(c, row.to_dict(), row.to_dict())
        rs += [{"reason": None, "feature": None}] * (3 - len(rs))
        recs.append({
            "alert_rank": i + 1,
            "txn_id": int(row.txn_id),
            "step": int(row.step),
            "day": int((row.step - 1) // 24 + 1),
            "hour": int(row.step % 24),
            "type": row.type,
            "amount": float(row.amount),
            "name_orig": row.nameOrig,
            "name_dest": row.nameDest,
            "old_balance_orig": float(row.oldbalanceOrg),
            "new_balance_orig": float(row.newbalanceOrig),
            "score": round(float(row.score), 4),
            "reason_1": rs[0]["reason"],
            "reason_2": rs[1]["reason"],
            "reason_3": rs[2]["reason"],
            # feature names behind the reasons, so you can group by them in SQL
            "reason_code_1": rs[0]["feature"],
            "reason_code_2": rs[1]["feature"],
            "reason_code_3": rs[2]["feature"],
            # The label is kept so the demo can show what the queue caught.
            # In real life this would be the analyst's decision, filled in later.
            "confirmed_fraud": bool(row.is_fraud),
            "status": "open",
        })
    alerts = pd.DataFrame(recs)
    con.register("alerts_df", alerts)
    con.execute("CREATE OR REPLACE TABLE alerts AS SELECT * FROM alerts_df")
    con.close()

    Path(report_dir).mkdir(exist_ok=True)
    Path(f"{report_dir}/metrics.json").write_text(json.dumps(metrics, indent=2))
    return metrics


if __name__ == "__main__":
    m = run()
    print(json.dumps(m, indent=2))
