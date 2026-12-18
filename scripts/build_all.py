"""Generate data, build DuckDB feature tables, train, and build the alert queue."""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fraudtriage import features, generate, train  # noqa: E402

data = ROOT / "data"
data.mkdir(exist_ok=True)
pq, db = data / "transactions.parquet", data / "fraud.duckdb"

t = time.perf_counter()
df = generate.generate()
df.to_parquet(pq, index=False)
print(f"generated {len(df):,} rows, {int(df.isFraud.sum())} fraud ({df.isFraud.mean():.3%}) "
      f"in {time.perf_counter() - t:.1f}s")

t = time.perf_counter()
n = features.build(str(db), str(pq))
print(f"feature table: {n:,} rows in {time.perf_counter() - t:.1f}s")

m = train.run(str(db), str(ROOT / "models"), str(ROOT / "reports"))
print(json.dumps(m, indent=2))
