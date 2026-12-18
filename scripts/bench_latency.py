"""Measure /score latency through the running API (one request at a time).

Start the API first:  uvicorn fraudtriage.api:app --port 8040
Then:                 python scripts/bench_latency.py
"""
import json
import statistics
import sys
import time
from pathlib import Path

import duckdb
import requests

ROOT = Path(__file__).resolve().parents[1]
URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8040/score"
N = 500

with duckdb.connect(str(ROOT / "data" / "fraud.duckdb"), read_only=True) as con:
    rows = con.execute(
        "SELECT step, type, amount, nameOrig, oldbalanceOrg, newbalanceOrig, nameDest, "
        "oldbalanceDest, newbalanceDest FROM transactions WHERE step > 552 "
        "USING SAMPLE reservoir(%d ROWS) REPEATABLE (1)" % N
    ).df().to_dict("records")

s = requests.Session()
s.post(URL, json=rows[0]).raise_for_status()  # warm-up
times, server = [], []
for r in rows:
    t = time.perf_counter()
    resp = s.post(URL, json=r)
    times.append((time.perf_counter() - t) * 1000)
    resp.raise_for_status()
    server.append(resp.json()["latency_ms"])

def pct(xs, p):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))], 2)

out = {"n": N, "p50_ms": pct(times, 50), "p95_ms": pct(times, 95), "mean_ms": round(statistics.mean(times), 2),
       "server_p50_ms": pct(server, 50), "server_p95_ms": pct(server, 95),
       "note": "client-side round trip over localhost, single thread, CPU-only i3 laptop"}
(ROOT / "reports").mkdir(exist_ok=True)
(ROOT / "reports" / "latency.json").write_text(json.dumps(out, indent=2))
print(json.dumps(out, indent=2))
