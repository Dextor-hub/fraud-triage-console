import pytest

from fraudtriage import features, generate


@pytest.fixture(scope="session")
def small_db(tmp_path_factory):
    """A small 3-day dataset with features built, shared by the tests."""
    d = tmp_path_factory.mktemp("data")
    df = generate.generate(n_steps=72, txns_per_step=120, n_customers=5000, fraud_events_per_step=2.0, seed=3)
    pq = d / "t.parquet"
    df.to_parquet(pq, index=False)
    db = d / "f.duckdb"
    features.build(str(db), str(pq))
    return str(db), df
