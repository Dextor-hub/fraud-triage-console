import random

from fraudtriage.casenote import check_note, numbers_in, template_note, write_note
from fraudtriage.features import FEATURES
from fraudtriage.reasons import describe, top_reasons

TXN = {"step": 601, "type": "TRANSFER", "amount": 182345.5, "nameOrig": "C100004521",
       "oldbalanceOrg": 182345.5, "newbalanceOrig": 0.0, "nameDest": "C500000017",
       "oldbalanceDest": 0.0, "newbalanceDest": 0.0}
F = {"is_transfer": 1, "is_cash_out": 0, "drains_account": 1, "hour_of_day": 1, "orig_txn_count_24h": 2,
     "dest_inbound_count_24h": 0, "cashout_matches_inbound": 0, "dest_zero_balances": 1, "inbound_3h": 0.0}


def test_top_reasons_only_positive_and_sorted():
    contribs = {"drains_account": 2.1, "is_transfer": 1.4, "hour_of_day": -0.3, "dest_zero_balances": 0.9,
                "log_amount": 0.2}
    rs = top_reasons(contribs, TXN, F)
    assert [r["feature"] for r in rs] == ["drains_account", "is_transfer", "dest_zero_balances"]
    assert "182,346" in rs[0]["reason"]


def test_every_feature_has_words():
    for name in FEATURES:
        assert describe(name, TXN, dict(F, amount_to_balance=1.0)) != name


def test_note_never_invents_numbers():
    """Every number in the note must come from the transaction, the score or the reasons."""
    rnd = random.Random(0)
    for _ in range(300):
        amt = round(rnd.uniform(10, 5_000_000), 2)
        ob = round(amt * rnd.choice([1, 1, 1.3, 4]), 2)
        txn = dict(TXN, step=rnd.randint(1, 720), amount=amt, oldbalanceOrg=ob,
                   newbalanceOrig=max(0.0, round(ob - amt, 2)), type=rnd.choice(["TRANSFER", "CASH_OUT", "PAYMENT"]))
        f = dict(F, hour_of_day=txn["step"] % 24, orig_txn_count_24h=rnd.randint(0, 9),
                 inbound_3h=rnd.choice([0.0, amt]), cashout_matches_inbound=rnd.randint(0, 1))
        feats = rnd.sample(FEATURES, 5)
        contribs = {k: rnd.uniform(-1, 2) for k in feats}
        reasons = top_reasons(contribs, txn, f)
        score = rnd.random()
        note = write_note(txn, score, reasons, f["inbound_3h"])
        assert check_note(note, txn, score, reasons, f["inbound_3h"]) == [], note


def test_checker_catches_made_up_number():
    reasons = [{"reason": "Emptied the sender's wallet (balance went from 182,346 to 0)"}]
    note = template_note(TXN, 0.97, reasons) + " The sender lost 250,000 last month."
    assert check_note(note, TXN, 0.97, reasons) == ["250000"]


def test_numbers_in():
    assert numbers_in("sent 1,82,345 at step 601, score 0.97") == {"182345", "601", "0.97"}
