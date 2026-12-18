import pytest
from fastapi.testclient import TestClient

from fraudtriage import api

pytestmark = pytest.mark.skipif(not (api.MODEL_DIR / "xgb.json").exists(), reason="train the model first")


@pytest.fixture(scope="module")
def client(small_db):
    api._scorer = api.Scorer(api.MODEL_DIR, small_db[0])
    yield TestClient(api.app)
    api._scorer = None


MULE_CASHOUT = {"step": 60, "type": "CASH_OUT", "amount": 250000.0, "nameOrig": "C599999999",
                "oldbalanceOrg": 250000.0, "newbalanceOrig": 0.0, "nameDest": "C900000001",
                "oldbalanceDest": 1000.0, "newbalanceDest": 251000.0}
SMALL_PAYMENT = {"step": 60, "type": "PAYMENT", "amount": 850.0, "nameOrig": "C100000001",
                 "oldbalanceOrg": 12000.0, "newbalanceOrig": 11150.0, "nameDest": "M100000005",
                 "oldbalanceDest": 0.0, "newbalanceDest": 0.0}


def test_score_shape(client):
    r = client.post("/score", json=SMALL_PAYMENT)
    assert r.status_code == 200
    body = r.json()
    assert 0 <= body["score"] <= 1
    assert len(body["reasons"]) <= 3
    assert all(x["contribution"] > 0 for x in body["reasons"])
    assert body["case_note"]


def test_real_fraud_scores_higher_than_payment(client, small_db):
    """Replay an actual fraud TRANSFER from the small dataset."""
    _, df = small_db
    f = df[(df.isFraud == 1) & (df.type == "TRANSFER") & (df.step > 30)].iloc[0]
    txn = {k: (v.item() if hasattr(v, "item") else v) for k, v in f.drop(["txn_id", "isFraud", "isFlaggedFraud"]).items()}
    fraud = client.post("/score", json=txn).json()
    legit = client.post("/score", json=SMALL_PAYMENT).json()
    assert fraud["score"] > legit["score"]
    assert fraud["reasons"], "a flagged transfer should come with reasons"


def test_bad_input_rejected(client):
    bad = dict(SMALL_PAYMENT, type="WIRE")
    assert client.post("/score", json=bad).status_code == 422
    bad = dict(SMALL_PAYMENT, amount=-5)
    assert client.post("/score", json=bad).status_code == 422


def test_health(client):
    assert client.get("/health").json()["ok"] is True
