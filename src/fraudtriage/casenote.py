"""Case-note writer: turns a score and its reasons into one paragraph.

The default path is plain templates, no model, no network. There is an
optional LLM rewrite when ANTHROPIC_API_KEY is set and use_llm=True, but its
output goes through the same number check as everything else: if the rewrite
contains any number that isn't in the input, we throw it away and return the
template note instead.
"""
from __future__ import annotations

import os
import re

from .reasons import fmt_money

NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")

NEXT_STEP = {
    "TRANSFER": "Hold the receiving account and call the sender on their registered number to confirm they made this transfer.",
    "CASH_OUT": "Check where this money came from in the last few hours and whether the account looks like a mule; block further cash-outs while checking.",
}


def numbers_in(text: str) -> set[str]:
    """All numbers in a string, normalised (commas removed)."""
    return {m.replace(",", "") for m in NUM_RE.findall(text)}


def allowed_numbers(txn: dict, score: float, reasons: list[dict], inbound_3h: float = 0.0) -> set[str]:
    """Every number the note is allowed to mention: the raw transaction fields,
    the score, and whatever already appears inside the reason strings."""
    vals = set()
    for k in ("step", "amount", "oldbalanceOrg", "newbalanceOrig", "oldbalanceDest", "newbalanceDest"):
        if k in txn:
            vals |= numbers_in(fmt_money(float(txn[k])))
            vals.add(str(int(txn[k])) if float(txn[k]).is_integer() else str(txn[k]))
    vals |= numbers_in(fmt_money(inbound_3h))
    vals |= numbers_in(f"{score:.2f}")
    # account ids carry digits too
    for k in ("nameOrig", "nameDest"):
        vals |= numbers_in(str(txn.get(k, "")))
    for r in reasons:
        vals |= numbers_in(r.get("reason") or "")
    return vals


def template_note(txn: dict, score: float, reasons: list[dict]) -> str:
    level = "high" if score >= 0.8 else "medium" if score >= 0.5 else "low"
    lines = [
        f"At step {txn['step']}, account {txn['nameOrig']} sent a {txn['type']} of "
        f"{fmt_money(float(txn['amount']))} to {txn['nameDest']}.",
        f"The model gave it a fraud score of {score:.2f}, which is {level} risk.",
    ]
    texts = [r["reason"] for r in reasons if r.get("reason")]
    if texts:
        lines.append("The main reasons: " + "; ".join(t[0].lower() + t[1:] for t in texts) + ".")
    else:
        lines.append("No single feature pushed the score up much.")
    if score >= 0.5:
        lines.append(NEXT_STEP.get(txn["type"], "Review the account's recent activity before releasing funds."))
    else:
        lines.append("No action needed unless other signals come in.")
    return " ".join(lines)


def check_note(note: str, txn: dict, score: float, reasons: list[dict], inbound_3h: float = 0.0) -> list[str]:
    """Numbers in the note that don't come from the input. Empty list = clean."""
    ok = allowed_numbers(txn, score, reasons, inbound_3h)
    return sorted(n for n in numbers_in(note) if n not in ok)


def _llm_note(base: str) -> str | None:  # pragma: no cover - needs a paid key
    try:
        import anthropic
    except ImportError:
        return None
    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=os.environ.get("CASENOTE_MODEL", "claude-opus-5-5"),
        max_tokens=300,
        messages=[{"role": "user", "content":
                   "Rewrite this fraud case note as one clear paragraph for a bank analyst. "
                   "Do not add any number that is not already in it.\n\n" + base}],
    )
    return msg.content[0].text.strip()


def write_note(txn: dict, score: float, reasons: list[dict], inbound_3h: float = 0.0,
               use_llm: bool = False) -> str:
    note = template_note(txn, score, reasons)
    if use_llm and os.environ.get("ANTHROPIC_API_KEY"):
        llm = _llm_note(note)
        if llm and not check_note(llm, txn, score, reasons, inbound_3h):
            return llm
    return note
