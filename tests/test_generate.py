from fraudtriage.generate import COLUMNS, generate


def test_schema_and_imbalance():
    df = generate(n_steps=48, seed=1)
    assert list(df.columns) == COLUMNS
    rate = df.isFraud.mean()
    assert 0.0005 < rate < 0.01  # heavily imbalanced, like PaySim
    assert set(df[df.isFraud == 1].type) <= {"TRANSFER", "CASH_OUT"}


def test_fraud_is_transfer_then_cash_out(small_db):
    _, df = small_db
    fraud = df[df.isFraud == 1]
    # every mule that cashed out first received a fraud TRANSFER at an earlier step
    first_in = fraud[fraud.type == "TRANSFER"].groupby("nameDest").step.min()
    for _, r in fraud[fraud.type == "CASH_OUT"].iterrows():
        assert r.nameOrig in first_in.index
        assert first_in[r.nameOrig] < r.step


def test_same_seed_same_data():
    a = generate(n_steps=24, seed=5)
    b = generate(n_steps=24, seed=5)
    assert a.equals(b)
