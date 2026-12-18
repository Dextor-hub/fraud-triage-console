"""Model vs rules baseline on the held-out test week."""
import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
st.set_page_config(page_title="Model metrics", layout="wide")
st.title("Model metrics")

path = ROOT / "reports" / "metrics.json"
if not path.exists():
    st.error("reports/metrics.json not found. Run the training script first.")
    st.stop()
m = json.loads(path.read_text())
s = m["split"]
st.caption(f"Test week: {s['test_rows']:,} transactions, {s['test_fraud']} of them fraud. "
           f"Training took {m['train_seconds']} s.")

keys = ["pr_auc", "precision@50", "precision@100", "precision@500", "recall@50", "recall@100", "recall@500"]
table = pd.DataFrame({"metric": keys,
                      "XGBoost": [m["model"][k] for k in keys],
                      "Rules baseline": [m["rules_baseline"][k] for k in keys]})
st.dataframe(table.style.format({"XGBoost": "{:.3f}", "Rules baseline": "{:.3f}"}), hide_index=True)

fig = go.Figure()
for name in ("XGBoost", "Rules baseline"):
    fig.add_bar(name=name, x=keys, y=table[name])
fig.update_layout(barmode="group", height=380, yaxis_range=[0, 1], margin=dict(t=10))
st.plotly_chart(fig, use_container_width=True)

lat = ROOT / "reports" / "latency.json"
if lat.exists():
    l = json.loads(lat.read_text())
    st.subheader("API latency")
    st.write(f"{l['n']} requests to /score, one at a time: p50 {l['p50_ms']} ms, p95 {l['p95_ms']} ms.")
