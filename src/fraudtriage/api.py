"""FastAPI scoring service.

POST /score with one PaySim-style transaction, get back a fraud score and the
top-3 reasons in plain words. History features (velocity, recent inbound
transfers) are looked up in the DuckDB file, opened read-only.

Run:  uvicorn fraudtriage.api:app --port 8040
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Literal

import duckdb
import numpy as np
import xgboost as xgb
from fastapi import FastAPI
from pydantic import BaseModel, Field

from .casenote import write_note
from .features import FEATURES, featurize_one
from .reasons import top_reasons

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = os.environ.get("FRAUD_DB", str(ROOT / "data" / "fraud.duckdb"))
MODEL_DIR = Path(os.environ.get("FRAUD_MODEL_DIR", str(ROOT / "models")))
ALERT_THRESHOLD = float(os.environ.get("ALERT_THRESHOLD", "0.5"))


class Txn(BaseModel):
    step: int = Field(ge=1, description="hour number, 1 = first hour of the data")
    type: Literal["CASH_IN", "CASH_OUT", "DEBIT", "PAYMENT", "TRANSFER"]
    amount: float = Field(gt=0)
    nameOrig: str
    oldbalanceOrg: float = Field(ge=0)
    newbalanceOrig: float = Field(ge=0)
    nameDest: str
    oldbalanceDest: float = Field(ge=0)
    newbalanceDest: float = Field(ge=0)


class Scorer:
    def __init__(self, model_dir: Path = MODEL_DIR, db_path: str | None = DB_PATH):
        meta = json.loads((model_dir / "meta.json").read_text())
        assert meta["features"] == FEATURES, "model was trained on a different feature list"
        self.best = meta["best_iteration"]
        self.booster = xgb.Booster()
        self.booster.load_model(str(model_dir / "xgb.json"))
        self.con = duckdb.connect(db_path, read_only=True) if db_path and Path(db_path).exists() else None
        # DuckDB connections aren't safe to share across threads without a
        # cursor each; a lock is simpler and the queries take a few ms.
        self.lock = threading.Lock()

    def score(self, txn: dict) -> dict:
        with self.lock:
            cur = self.con.cursor() if self.con is not None else None
            f = featurize_one(txn, cur)
        x = np.array([[f[c] for c in FEATURES]], dtype=float)
        d = xgb.DMatrix(x, feature_names=FEATURES)
        p = float(self.booster.predict(d, iteration_range=(0, self.best))[0])
        contribs = self.booster.predict(d, pred_contribs=True, iteration_range=(0, self.best))[0]
        reasons = top_reasons(dict(zip(FEATURES, contribs[:-1])), txn, f)
        return {"score": round(p, 4), "alert": p >= ALERT_THRESHOLD, "reasons": reasons,
                "features": {k: f[k] for k in FEATURES}, "inbound_3h": f["inbound_3h"]}


app = FastAPI(title="Fraud Triage Console", version="0.1.0")
_scorer: Scorer | None = None


def get_scorer() -> Scorer:
    global _scorer
    if _scorer is None:
        _scorer = Scorer()
    return _scorer


@app.get("/health")
def health():
    s = get_scorer()
    return {"ok": True, "history_db": s.con is not None, "threshold": ALERT_THRESHOLD}


@app.post("/score")
def score(txn: Txn):
    t0 = time.perf_counter()
    data = txn.model_dump()
    out = get_scorer().score(data)
    out["case_note"] = write_note(data, out["score"], out["reasons"], out["inbound_3h"])
    out["latency_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    return out
