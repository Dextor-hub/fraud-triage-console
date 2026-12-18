import duckdb
import pytest

from fraudtriage.features import FEATURES, featurize_one


def test_sql_and_python_features_agree(small_db):
    """The API computes features one row at a time in Python. They must match
    the batch SQL features the model was trained on."""
    db, _ = small_db
    con = duckdb.connect(db, read_only=True)
    rows = con.execute(
        "SELECT t.*, f.* EXCLUDE (txn_id, step) FROM transactions t JOIN features f USING (txn_id) "
        "WHERE t.step > 30 AND (t.isFraud = 1 OR t.txn_id % 37 = 0) LIMIT 400"
    ).df().to_dict("records")
    assert len(rows) > 100
    for r in rows:
        f = featurize_one(r, con)
        for c in FEATURES:
            assert f[c] == pytest.approx(r[c], rel=1e-9, abs=1e-9), (c, r["txn_id"])
    con.close()


def test_no_future_leakage(small_db):
    """History features only use earlier steps."""
    db, _ = small_db
    con = duckdb.connect(db, read_only=True)
    first = con.execute("SELECT min(step) FROM transactions").fetchone()[0]
    bad = con.execute(
        "SELECT count(*) FROM features WHERE step = ? AND (orig_txn_count_24h > 0 OR dest_inbound_count_24h > 0 "
        "OR inbound_3h > 0)", [first]).fetchone()[0]
    assert bad == 0
    con.close()


def test_mule_cashout_flagged(small_db):
    db, _ = small_db
    con = duckdb.connect(db, read_only=True)
    share = con.execute(
        "SELECT avg(cashout_matches_inbound) FROM features f JOIN transactions t USING (txn_id) "
        "WHERE t.isFraud = 1 AND t.type = 'CASH_OUT'").fetchone()[0]
    assert share > 0.5
    con.close()
