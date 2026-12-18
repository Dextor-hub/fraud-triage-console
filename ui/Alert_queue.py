"""Streamlit alert queue. Run: streamlit run ui/Alert_queue.py --server.port 8541"""
from __future__ import annotations

import sys
from pathlib import Path

import duckdb
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from fraudtriage.casenote import write_note  # noqa: E402

DB = ROOT / "data" / "fraud.duckdb"

st.set_page_config(page_title="Fraud alert queue", layout="wide")


@st.cache_data
def load_alerts():
    with duckdb.connect(str(DB), read_only=True) as con:
        return con.execute("SELECT * FROM alerts ORDER BY alert_rank").df()


if not DB.exists():
    st.error("No data yet. Run `python scripts/build_all.py` first.")
    st.stop()

alerts = load_alerts()

st.title("Fraud alert queue")
st.caption("Test period only (days 24-30 of the synthetic PaySim-style data). "
           "Highest model score first. Reasons come from XGBoost SHAP values.")

with st.sidebar:
    st.header("Filters")
    types = st.multiselect("Type", sorted(alerts.type.unique()), default=sorted(alerts.type.unique()))
    min_score = st.slider("Minimum score", 0.0, 1.0, 0.5, 0.05)
    show_n = st.selectbox("Show top", [50, 100, 250, 500, 1000], index=1)

view = alerts[alerts.type.isin(types) & (alerts.score >= min_score)].head(show_n)

c1, c2, c3, c4 = st.columns(4)
c1.metric("Alerts shown", f"{len(view):,}")
c2.metric("Total amount", f"{view.amount.sum():,.0f}")
c3.metric("Confirmed fraud in view", f"{int(view.confirmed_fraud.sum()):,}")
hit = view.confirmed_fraud.mean() if len(view) else 0
c4.metric("Hit rate", f"{hit:.0%}")

left, right = st.columns([3, 2])
with left:
    st.subheader("Queue")
    cols = ["alert_rank", "score", "day", "hour", "type", "amount", "name_orig", "name_dest",
            "reason_1", "confirmed_fraud"]
    st.dataframe(view[cols], hide_index=True, height=420,
                 column_config={"amount": st.column_config.NumberColumn(format="%.0f"),
                                "score": st.column_config.ProgressColumn(min_value=0, max_value=1, format="%.3f")})
with right:
    st.subheader("Score spread")
    # plotly drew nothing when colouring by a bool column, so use text labels
    spread = alerts.assign(outcome=alerts.confirmed_fraud.map({True: "Fraud", False: "Not fraud"}))
    fig = px.histogram(spread, x="score", color="outcome", nbins=40, log_y=True,
                       color_discrete_map={"Fraud": "#c0392b", "Not fraud": "#7f8c8d"},
                       labels={"outcome": "Outcome", "score": "Model score (all 1,000 queued alerts)"})
    fig.update_layout(height=420, margin=dict(l=10, r=10, t=10, b=10), bargap=0.05)
    st.plotly_chart(fig, use_container_width=True)

st.subheader("Look at one alert")
if len(view):
    rank = st.selectbox("Alert rank", view.alert_rank.tolist())
    a = view[view.alert_rank == rank].iloc[0]
    st.markdown(f"**{a.type}** of **{a.amount:,.0f}** from `{a.name_orig}` to `{a.name_dest}` "
                f"on day {a.day}, hour {a.hour}. Score **{a.score:.3f}**.")
    reasons = [r for r in (a.reason_1, a.reason_2, a.reason_3) if r]
    for i, r in enumerate(reasons, 1):
        st.write(f"{i}. {r}")
    txn = {"step": int(a.step), "type": a.type, "amount": a.amount, "nameOrig": a.name_orig,
           "nameDest": a.name_dest, "oldbalanceOrg": a.old_balance_orig, "newbalanceOrig": a.new_balance_orig}
    st.info(write_note(txn, float(a.score), [{"reason": r} for r in reasons]))
else:
    st.write("Nothing matches the filters.")
