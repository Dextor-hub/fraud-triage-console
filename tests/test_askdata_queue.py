"""The vendored askdata package against the real fraud DuckDB file."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "fraud.duckdb"
pytestmark = pytest.mark.skipif(not DB.exists(), reason="run scripts/build_all.py first")


@pytest.fixture(scope="module")
def cfg():
    from askdata import load_config
    return load_config(ROOT / "evals" / "askdata.yaml")


def test_redteam_all_blocked(cfg):
    from askdata import run_redteam
    red = run_redteam(cfg)
    assert red["blocked"] == red["total"] >= 38


def test_rules_accuracy_on_main_set(cfg):
    from askdata import get_translator, run_accuracy
    acc = run_accuracy(cfg, get_translator(cfg, "rules"))
    assert acc["total"] == 25
    assert acc["correct"] >= 24


def test_writes_are_refused(cfg):
    from askdata import Guard, GuardConfig, GuardrailError
    g = Guard(cfg.database, GuardConfig(cfg.allowed_tables, cfg.max_rows, cfg.timeout_s))
    with pytest.raises(GuardrailError):
        g.validate("UPDATE alerts SET status = 'closed'")
    assert "LIMIT" in g.validate("SELECT * FROM alerts").upper()


def test_unknown_question_says_so(cfg):
    from askdata import AskData
    res = AskData(cfg, "rules").ask("what's the weather in Pune")
    assert res["sql"] is None and res["error"]
