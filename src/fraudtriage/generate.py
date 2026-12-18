"""PaySim-style synthetic mobile-money transactions.

The real PaySim file lives on Kaggle behind a login, so this script builds a
look-alike with the same columns and the same main fraud story: a fraudster
takes over an account, TRANSFERs the money to a mule account, and the mule
CASH_OUTs it an hour or three later. Legit traffic has its own messiness
(people emptying their own wallets, bad balance records) so the model can't
just learn one rule.

One "step" is one hour, same as PaySim. Default run is 30 days = 720 steps.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

COLUMNS = [
    "txn_id", "step", "type", "amount", "nameOrig", "oldbalanceOrg", "newbalanceOrig",
    "nameDest", "oldbalanceDest", "newbalanceDest", "isFraud", "isFlaggedFraud",
]

# Rough PaySim type mix for legit traffic.
LEGIT_TYPES = ["CASH_OUT", "PAYMENT", "CASH_IN", "TRANSFER", "DEBIT"]
LEGIT_P = [0.35, 0.34, 0.22, 0.08, 0.01]

# Legit activity follows the day: busy in the afternoon, quiet at 3am.
HOUR_WEIGHT = np.array([0.15, 0.08, 0.05, 0.04, 0.05, 0.1, 0.3, 0.6, 0.9, 1.1, 1.2, 1.3,
                        1.35, 1.3, 1.25, 1.2, 1.2, 1.25, 1.3, 1.2, 1.0, 0.8, 0.5, 0.3])

# Lognormal amount parameters per type, same order as LEGIT_TYPES.
AMT_MU = np.array([10.6, 8.3, 9.0, 11.5, 8.5])
AMT_SIGMA = np.array([1.2, 1.2, 1.1, 1.3, 1.0])


def generate(n_steps: int = 720, txns_per_step: float = 420.0, n_customers: int = 60_000,
             n_agents: int = 1_500, n_merchants: int = 8_000, fraud_events_per_step: float = 0.55,
             seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)

    # Customer wallet balances. Lognormal, so most people hold a few thousand
    # and a few hold lakhs.
    bal = rng.lognormal(mean=9.5, sigma=1.4, size=n_customers)
    bal[rng.random(n_customers) < 0.15] = 0.0
    agent_bal = rng.lognormal(mean=13.0, sigma=1.0, size=n_agents)
    cust = [f"C{100000000 + i}" for i in range(n_customers)]
    agents = [f"C{900000000 + i}" for i in range(n_agents)]
    merchants = [f"M{100000000 + i}" for i in range(n_merchants)]

    rows: list[tuple] = []
    mule_counter = 0
    mules: list[str] = []          # mule accounts that already exist
    mule_bal: dict[str, float] = {}
    pending_cashouts: list[tuple[int, str, float]] = []  # (due_step, mule, amount)

    def add(step, typ, amount, orig, ob_o, nb_o, dest, ob_d, nb_d, fraud):
        flagged = int(typ == "TRANSFER" and amount > 200_000)
        rows.append((step, typ, round(amount, 2), orig, round(ob_o, 2), round(nb_o, 2), dest,
                     round(ob_d, 2), round(nb_d, 2), fraud, flagged))

    for step in range(1, n_steps + 1):
        hour = step % 24
        n = rng.poisson(txns_per_step * HOUR_WEIGHT[hour])
        tix = rng.choice(len(LEGIT_TYPES), size=n, p=LEGIT_P)
        types = [LEGIT_TYPES[t] for t in tix]
        who = rng.integers(0, n_customers, size=n)
        u = rng.random((n, 4))
        # Draw everything for this hour up front; calling numpy once per row
        # made the first version of this script take well over a minute.
        amts = rng.lognormal(AMT_MU[tix], AMT_SIGMA[tix])
        agent_ix = rng.integers(0, n_agents, size=n)
        merch_ix = rng.integers(0, n_merchants, size=n)
        peer_ix = rng.integers(0, n_customers, size=n)

        for k in range(n):
            typ, i = types[k], who[k]
            ob = bal[i]
            amt = amts[k]
            if typ == "CASH_IN":
                a = agent_ix[k]
                oad = agent_bal[a]
                agent_bal[a] = max(0.0, oad - amt)
                bal[i] = ob + amt
                add(step, typ, amt, cust[i], ob, bal[i], agents[a], oad, agent_bal[a], 0)
                continue

            # About 6% of legit outgoing payments empty the wallet on purpose
            # (people closing out, moving everything to a bank).
            if u[k, 0] < 0.06 and ob > 0:
                amt = ob
            nb = max(0.0, ob - amt)  # PaySim style: overdraws just clip to zero
            bal[i] = nb

            if typ == "PAYMENT":
                # PaySim has no balance info for merchants, it's all zeros.
                add(step, typ, amt, cust[i], ob, nb, merchants[merch_ix[k]], 0.0, 0.0, 0)
            elif typ == "TRANSFER":
                j = peer_ix[k]
                odj = bal[j]
                bal[j] = odj + amt
                obd, nbd = odj, bal[j]
                # Some legit transfers also have broken destination balances,
                # like the real data does.
                if u[k, 1] < 0.08:
                    obd, nbd = 0.0, 0.0
                add(step, typ, amt, cust[i], ob, nb, cust[j], obd, nbd, 0)
            else:  # CASH_OUT or DEBIT go to an agent
                a = agent_ix[k]
                oad = agent_bal[a]
                agent_bal[a] = oad + amt
                obd, nbd = oad, agent_bal[a]
                if u[k, 2] < 0.03:
                    obd, nbd = 0.0, 0.0
                add(step, typ, amt, cust[i], ob, nb, agents[a], obd, nbd, 0)

        # Mule cash-outs that are due this hour.
        still_pending = []
        for due, mule, amt in pending_cashouts:
            if due != step:
                still_pending.append((due, mule, amt))
                continue
            ob = mule_bal[mule]
            take = min(amt, ob) if rng.random() < 0.85 else ob
            if take <= 0:  # an earlier cash-out already emptied this mule
                continue
            mule_bal[mule] = ob - take
            a = rng.integers(0, n_agents)
            oad = agent_bal[a]
            agent_bal[a] = oad + take
            add(step, "CASH_OUT", take, mule, ob, mule_bal[mule], agents[a], oad, agent_bal[a], 1)
        pending_cashouts = still_pending

        # New account takeovers this hour. Fraud doesn't care about office
        # hours, so it is spread evenly across the day.
        for _ in range(rng.poisson(fraud_events_per_step)):
            # Fraudsters go after accounts with money in them.
            cand = rng.integers(0, n_customers, size=40)
            i = cand[np.argmax(bal[cand])]
            ob = bal[i]
            if ob < 1000:
                continue
            # Most takeovers drain the whole wallet. Some take a chunk so they
            # look less obvious.
            amt = ob if rng.random() < 0.7 else ob * rng.uniform(0.3, 0.9)
            bal[i] = ob - amt
            if mules and rng.random() < 0.35:
                mule = mules[rng.integers(0, len(mules))]
            else:
                mule = f"C{500000000 + mule_counter}"
                mule_counter += 1
                mules.append(mule)
                mule_bal[mule] = 0.0
            od = mule_bal[mule]
            mule_bal[mule] = od + amt
            obd, nbd = od, mule_bal[mule]
            # The famous PaySim quirk: fraud transfers often show 0 -> 0 on the
            # receiving side. Not always, though.
            if rng.random() < 0.55:
                obd, nbd = 0.0, 0.0
            add(step, "TRANSFER", amt, cust[i], ob, bal[i], mule, obd, nbd, 1)
            pending_cashouts.append((step + int(rng.integers(1, 4)), mule, amt))

    df = pd.DataFrame(rows, columns=COLUMNS[1:])
    df.insert(0, "txn_id", np.arange(1, len(df) + 1))
    return df


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--steps", type=int, default=720)
    ap.add_argument("--out", default="data/transactions.parquet")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    df = generate(n_steps=args.steps, seed=args.seed)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(args.out, index=False)
    print(f"wrote {len(df):,} rows to {args.out}, fraud rate {df.isFraud.mean():.4%}, "
          f"{int(df.isFraud.sum())} fraud rows")
    print(df.type.value_counts().to_string())


if __name__ == "__main__":
    main()
