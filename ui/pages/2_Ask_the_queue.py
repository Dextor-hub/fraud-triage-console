"""Ask the alert queue in plain English (text-to-SQL through askdata)."""
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from askdata import AskData  # noqa: E402

st.set_page_config(page_title="Ask the queue", layout="wide")
st.title("Ask the queue")
st.caption("Plain-English questions become a single read-only SELECT on the alerts and "
           "transactions tables. Offline rules by default; Claude only if ANTHROPIC_API_KEY is set.")


@st.cache_resource
def get_engine():
    return AskData(str(ROOT / "evals" / "askdata.yaml"), translator="auto")


EXAMPLES = [
    "How many alerts have a score above 0.95?",
    "Which receiving accounts got the most flagged transfers?",
    "What share of the top 100 alerts were real fraud?",
    "Show alerts by hour of day",
    "What are the most common reasons for alerts?",
    "How many transactions did the old isFlaggedFraud rule catch?",
]

if "q" not in st.session_state:
    st.session_state.q = EXAMPLES[1]
cols = st.columns(3)
for i, ex in enumerate(EXAMPLES):
    if cols[i % 3].button(ex, use_container_width=True):
        st.session_state.q = ex

q = st.text_input("Your question", key="q")
if q:
    res = get_engine().ask(q)
    st.write(f"Translator: **{res['translator']}**"
             + (f", intent `{res['intent']}`" if res.get("intent") else "")
             + f", {res['elapsed_ms']:.0f} ms")
    if res.get("sql"):
        st.code(res["sql"], language="sql", wrap_lines=True)
    if res.get("error"):
        st.warning(res["error"])
    else:
        df = pd.DataFrame(res["rows"], columns=res["columns"])
        if res.get("truncated"):
            st.caption("Result was cut to the row limit.")
        st.dataframe(df, hide_index=True)
        # A quick chart when the answer is "label, number" with a few rows.
        if df.shape[1] == 2 and 1 < len(df) <= 40 and pd.api.types.is_numeric_dtype(df.iloc[:, 1]):
            fig = px.bar(df, x=df.columns[0], y=df.columns[1])
            fig.update_layout(height=320, margin=dict(t=10))
            st.plotly_chart(fig, use_container_width=True)
