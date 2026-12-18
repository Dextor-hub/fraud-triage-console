"""Turn per-feature SHAP contributions into reasons an analyst can read.

XGBoost can return SHAP values itself (`pred_contribs=True`), so there is no
need for the separate shap package. We keep the features that pushed the score
UP the most and describe each one using the transaction's own numbers.
"""
from __future__ import annotations


def fmt_money(x: float) -> str:
    return f"{x:,.0f}"


def describe(feature: str, txn: dict, f: dict) -> str:
    """Plain-words description of one feature for this transaction."""
    amt = float(txn["amount"])
    ob = float(txn["oldbalanceOrg"])
    if feature == "drains_account":
        if f["drains_account"]:
            return f"Emptied the sender's wallet (balance went from {fmt_money(ob)} to 0)"
        return "Sender kept money in the wallet after this payment"
    if feature == "amount_to_balance":
        pct = 100 * min(amt / ob, 1.0) if ob > 0 else 100
        return f"Amount was {pct:.0f}% of what the sender had ({fmt_money(amt)} of {fmt_money(ob)})"
    if feature == "is_transfer":
        return "It is a TRANSFER to another customer, the usual first step of a takeover" \
            if f["is_transfer"] else "Not a TRANSFER"
    if feature == "is_cash_out":
        return "It is a CASH_OUT, the usual second step where money leaves the system" \
            if f["is_cash_out"] else "Not a CASH_OUT"
    if feature == "log_amount":
        return f"Large amount for this kind of payment ({fmt_money(amt)})"
    if feature == "log_old_balance_orig":
        return f"Sender's wallet held a lot of money before this ({fmt_money(ob)})"
    if feature == "orig_balance_gap":
        return "Sender's balances don't add up (old balance minus amount doesn't equal new balance)"
    if feature == "dest_balance_gap":
        return "Receiver's balances don't add up after the money arrived"
    if feature == "dest_zero_balances":
        return "Receiving account shows 0 before and 0 after, so the money didn't show up there"
    if feature == "hour_of_day":
        return f"Happened at hour {f['hour_of_day']} of the day"
    if feature == "orig_txn_count_24h":
        return f"Sender made {f['orig_txn_count_24h']} other transactions in the previous 24 hours"
    if feature == "dest_inbound_count_24h":
        return f"Receiving account got {f['dest_inbound_count_24h']} payments in the previous 24 hours"
    if feature == "log_orig_inbound_transfer_3h":
        inbound = float(f.get("inbound_3h", 0.0))
        if inbound > 0:
            return f"Sender received {fmt_money(inbound)} by TRANSFER in the previous 3 hours"
        return "Sender received no TRANSFER in the previous 3 hours"
    if feature == "cashout_matches_inbound":
        return "Cashed out the same amount that was transferred in just before (mule pattern)" \
            if f["cashout_matches_inbound"] else "Cash-out amount doesn't match a recent incoming transfer"
    return feature


# Contributions are in log-odds. Anything below this barely moves the score,
# and showing it as a "reason" would just be noise to the analyst.
MIN_CONTRIB = 0.05


def top_reasons(contribs: dict[str, float], txn: dict, f: dict, k: int = 3) -> list[dict]:
    """Top-k features that raised the fraud score, with plain-words text."""
    ups = sorted(((c, name) for name, c in contribs.items() if c >= MIN_CONTRIB), reverse=True)[:k]
    return [{"feature": name, "contribution": round(float(c), 4), "reason": describe(name, txn, f)}
            for c, name in ups]
