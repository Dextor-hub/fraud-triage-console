"""A simple rules baseline, the kind of thing a fraud team might start with.

Each rule that fires adds one point. Ties are broken by amount, bigger first,
so the baseline also gives a full ranking and we can compare precision@k
fairly against the model.
"""
from __future__ import annotations

import pandas as pd

RULES = {
    "transfer_or_cash_out": "type is TRANSFER or CASH_OUT",
    "drains_account": "sender balance goes to zero",
    "big_amount": "amount over 2,00,000 (PaySim's own isFlaggedFraud threshold)",
    "dest_zero_balances": "receiver shows 0 before and after",
}


def rule_score(feat: pd.DataFrame, amount: pd.Series) -> pd.Series:
    pts = (
        (feat["is_transfer"] + feat["is_cash_out"]).clip(upper=1)
        + feat["drains_account"]
        + (amount > 200_000).astype(int)
        + feat["dest_zero_balances"]
    )
    # amount is at most ~1e8 here, so this keeps the points as the main key
    return pts + amount.rank(pct=True) * 0.5
