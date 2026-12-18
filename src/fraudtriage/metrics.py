"""Ranking metrics for an alert queue."""
from __future__ import annotations

import numpy as np
from sklearn.metrics import average_precision_score


def at_k(y_true, scores, k: int) -> tuple[float, float]:
    """precision@k and recall@k: of the k highest scores, how many are fraud,
    and what share of all fraud did those k catch."""
    y = np.asarray(y_true)
    order = np.argsort(-np.asarray(scores), kind="stable")[:k]
    hits = int(y[order].sum())
    total = int(y.sum())
    return hits / k, (hits / total if total else 0.0)


def report(y_true, scores, ks=(50, 100, 500)) -> dict:
    out = {"pr_auc": float(average_precision_score(y_true, scores))}
    for k in ks:
        p, r = at_k(y_true, scores, k)
        out[f"precision@{k}"] = p
        out[f"recall@{k}"] = r
    return out
