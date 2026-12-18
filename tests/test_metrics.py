from fraudtriage.metrics import at_k, report


def test_at_k():
    y = [1, 0, 1, 0, 0, 1]
    s = [0.9, 0.8, 0.7, 0.1, 0.2, 0.05]
    p, r = at_k(y, s, 2)
    assert p == 0.5 and r == 1 / 3
    p, r = at_k(y, s, 3)
    assert p == 2 / 3 and r == 2 / 3


def test_report_keys():
    out = report([0, 1, 0, 1], [0.1, 0.9, 0.2, 0.8], ks=(1, 2))
    assert out["pr_auc"] == 1.0
    assert out["precision@2"] == 1.0 and out["recall@1"] == 0.5
