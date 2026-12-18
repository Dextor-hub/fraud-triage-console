"""Feature tables in DuckDB, plus the same features for one transaction.

Batch features are built in SQL (fast, and the analyst can read them). The API
scores one transaction at a time, so `featurize_one` computes the exact same
columns in Python with a couple of small history lookups. A test checks the
two paths agree on real rows.

All "history" features only look at earlier hours (steps strictly before the
current one), so nothing leaks from the future.
"""
from __future__ import annotations

import math

import duckdb

FEATURES = [
    "is_transfer",
    "is_cash_out",
    "log_amount",
    "log_old_balance_orig",
    "amount_to_balance",
    "drains_account",
    "orig_balance_gap",
    "dest_balance_gap",
    "dest_zero_balances",
    "hour_of_day",
    "orig_txn_count_24h",
    "dest_inbound_count_24h",
    "log_orig_inbound_transfer_3h",
    "cashout_matches_inbound",
]

# Columns computed from the row alone. Written once as SQL expressions so the
# batch path and the single-row path in DuckDB use identical logic.
_ROW_SQL = """
    CASE WHEN t.type = 'TRANSFER' THEN 1 ELSE 0 END AS is_transfer,
    CASE WHEN t.type = 'CASH_OUT' THEN 1 ELSE 0 END AS is_cash_out,
    ln(1 + t.amount) AS log_amount,
    ln(1 + t.oldbalanceOrg) AS log_old_balance_orig,
    least(t.amount / (t.oldbalanceOrg + 1), 10.0) AS amount_to_balance,
    CASE WHEN t.oldbalanceOrg > 0 AND t.newbalanceOrig = 0 THEN 1 ELSE 0 END AS drains_account,
    (t.oldbalanceOrg - t.amount - t.newbalanceOrig) / (t.amount + 1) AS orig_balance_gap,
    CASE WHEN t.nameDest LIKE 'M%' THEN 0
         ELSE (t.oldbalanceDest + t.amount - t.newbalanceDest) / (t.amount + 1) END AS dest_balance_gap,
    CASE WHEN t.nameDest NOT LIKE 'M%' AND t.oldbalanceDest = 0 AND t.newbalanceDest = 0
         THEN 1 ELSE 0 END AS dest_zero_balances,
    t.step % 24 AS hour_of_day
"""

BUILD_SQL = f"""
CREATE OR REPLACE TABLE transactions AS SELECT * FROM read_parquet('{{parquet}}');

CREATE OR REPLACE TABLE features AS
WITH orig_hist AS (
    -- how many transactions this sender made in the previous 24 hours
    SELECT t.txn_id, count(h.txn_id) AS orig_txn_count_24h
    FROM transactions t
    LEFT JOIN transactions h
      ON h.nameOrig = t.nameOrig AND h.step BETWEEN t.step - 24 AND t.step - 1
    GROUP BY t.txn_id
),
dest_hist AS (
    -- how many payments landed in the receiving account in the previous 24 hours
    SELECT t.txn_id, count(h.txn_id) AS dest_inbound_count_24h
    FROM transactions t
    LEFT JOIN transactions h
      ON h.nameDest = t.nameDest AND h.step BETWEEN t.step - 24 AND t.step - 1
    WHERE t.nameDest NOT LIKE 'M%'
    GROUP BY t.txn_id
),
inbound AS (
    -- money TRANSFERred into the sender in the previous 3 hours
    SELECT t.txn_id, coalesce(sum(h.amount), 0) AS inbound_3h
    FROM transactions t
    LEFT JOIN transactions h
      ON h.nameDest = t.nameOrig AND h.type = 'TRANSFER' AND h.step BETWEEN t.step - 3 AND t.step - 1
    GROUP BY t.txn_id
)
SELECT
    t.txn_id, t.step, t.isFraud AS is_fraud,
    {_ROW_SQL},
    o.orig_txn_count_24h,
    coalesce(d.dest_inbound_count_24h, 0) AS dest_inbound_count_24h,
    ln(1 + i.inbound_3h) AS log_orig_inbound_transfer_3h,
    i.inbound_3h,
    CASE WHEN t.type = 'CASH_OUT' AND i.inbound_3h > 0
              AND abs(t.amount - i.inbound_3h) / t.amount < 0.01 THEN 1 ELSE 0 END
        AS cashout_matches_inbound
FROM transactions t
JOIN orig_hist o USING (txn_id)
LEFT JOIN dest_hist d USING (txn_id)
JOIN inbound i USING (txn_id)
ORDER BY t.txn_id;
"""


def build(db_path: str, parquet_path: str) -> int:
    con = duckdb.connect(db_path)
    con.execute(BUILD_SQL.replace("{parquet}", parquet_path.replace("\\", "/")))
    n = con.execute("SELECT count(*) FROM features").fetchone()[0]
    con.close()
    return n


def featurize_one(txn: dict, con: duckdb.DuckDBPyConnection | None) -> dict:
    """Features for one transaction. `con` is used for the history lookups;
    pass None to treat the account as having no history."""
    typ = txn["type"]
    amount = float(txn["amount"])
    ob_o, nb_o = float(txn["oldbalanceOrg"]), float(txn["newbalanceOrig"])
    ob_d, nb_d = float(txn["oldbalanceDest"]), float(txn["newbalanceDest"])
    dest, orig, step = txn["nameDest"], txn["nameOrig"], int(txn["step"])
    merchant = dest.startswith("M")

    f = {
        "is_transfer": int(typ == "TRANSFER"),
        "is_cash_out": int(typ == "CASH_OUT"),
        "log_amount": math.log1p(amount),
        "log_old_balance_orig": math.log1p(ob_o),
        "amount_to_balance": min(amount / (ob_o + 1), 10.0),
        "drains_account": int(ob_o > 0 and nb_o == 0),
        "orig_balance_gap": (ob_o - amount - nb_o) / (amount + 1),
        "dest_balance_gap": 0.0 if merchant else (ob_d + amount - nb_d) / (amount + 1),
        "dest_zero_balances": int((not merchant) and ob_d == 0 and nb_d == 0),
        "hour_of_day": step % 24,
    }

    orig_cnt = dest_cnt = 0
    inbound = 0.0
    if con is not None:
        orig_cnt, inbound = con.execute(
            """SELECT
                 (SELECT count(*) FROM transactions WHERE nameOrig = $o AND step BETWEEN $s - 24 AND $s - 1),
                 (SELECT coalesce(sum(amount), 0) FROM transactions
                   WHERE nameDest = $o AND type = 'TRANSFER' AND step BETWEEN $s - 3 AND $s - 1)""",
            {"o": orig, "s": step},
        ).fetchone()
        if not merchant:
            dest_cnt = con.execute(
                "SELECT count(*) FROM transactions WHERE nameDest = $d AND step BETWEEN $s - 24 AND $s - 1",
                {"d": dest, "s": step},
            ).fetchone()[0]
    inbound = float(inbound)
    f["orig_txn_count_24h"] = int(orig_cnt)
    f["dest_inbound_count_24h"] = int(dest_cnt)
    f["log_orig_inbound_transfer_3h"] = math.log1p(inbound)
    f["cashout_matches_inbound"] = int(
        typ == "CASH_OUT" and inbound > 0 and abs(amount - inbound) / amount < 0.01
    )
    f["inbound_3h"] = inbound  # raw value, handy for reason text
    return f
