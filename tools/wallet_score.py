"""Wallet Intelligence — Follow Score dari FOMO leaderboard (konsep mage).

Skor 0-100 dari 6 komponen:
  30% PnL Quality | 20% PnL/Trade | 20% Trade-History Depth
  15% PnL/Volume | 10% Volume/Capital | 5% Trade-Count Sweet Spot

Output: data/wallet/wallet_scores.csv (top N wallet + skor + address).
"""
from __future__ import annotations

import csv
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSV = ROOT / "data" / "wallet" / "fomo_leaderboard.csv"
OUT = ROOT / "data" / "wallet" / "wallet_scores.csv"

# bobot per komponen (konsep PDF)
W = {
    "pnl_quality": 0.30,
    "pnl_per_trade": 0.20,
    "depth": 0.20,
    "pnl_per_volume": 0.15,
    "volume_activity": 0.10,
    "trade_sweetspot": 0.05,
}

# trade-count sweet spot: terlalu sedikit = low evidence, terlalu banyak = high-freq
TRADE_SWEET_MIN = 50
TRADE_SWEET_MAX = 1500


def load() -> list[dict]:
    if not CSV.exists():
        print(f"CSV tidak ada: {CSV}")
        sys.exit(1)
    with open(CSV, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def minmax(values: list[float]) -> dict:
    lo, hi = min(values), max(values)
    return {"lo": lo, "hi": hi}


def norm(v: float, lo: float, hi: float) -> float:
    if hi <= lo:
        return 1.0
    return (v - lo) / (hi - lo)


def main(top: int = 30) -> int:
    rows = load()
    # hanya wallet dengan data PnL (166)
    valid = []
    for r in rows:
        try:
            pnl = float(r["pnl"] or 0)
            trades = int(r["numTrades"] or 0)
            vol = float(r["totalVolume"] or 0)
            holdings = float(r["totalHoldings"] or 0)
        except (ValueError, TypeError):
            continue
        if pnl == 0 and trades == 0:
            continue
        valid.append({"row": r, "pnl": pnl, "trades": trades, "vol": vol,
                      "holdings": holdings, "pnl_t": pnl / trades if trades else 0,
                      "pnl_v": pnl / vol if vol else 0, "v_c": vol / holdings if holdings else 0})

    n = len(valid)
    # normalisasi min-max per metrik
    m_pnl = minmax([v["pnl"] for v in valid])
    m_pnlt = minmax([v["pnl_t"] for v in valid])
    m_depth = minmax([v["trades"] for v in valid])
    m_pnlv = minmax([v["pnl_v"] for v in valid])
    m_vc = minmax([v["v_c"] for v in valid])

    for v in valid:
        pnl_quality = norm(v["pnl"], m_pnl["lo"], m_pnl["hi"])
        pnl_per_trade = norm(v["pnl_t"], m_pnlt["lo"], m_pnlt["hi"])
        depth = norm(v["trades"], m_depth["lo"], m_depth["hi"])
        pnl_per_volume = norm(v["pnl_v"], m_pnlv["lo"], m_pnlv["hi"])
        vol_activity = norm(v["v_c"], m_vc["lo"], m_vc["hi"])
        # trade sweet spot: gaussian-ish, puncak di ~300
        t = v["trades"]
        sweet = max(0.0, 1 - abs(t - 300) / 1200)

        score = (W["pnl_quality"] * pnl_quality +
                 W["pnl_per_trade"] * pnl_per_trade +
                 W["depth"] * depth +
                 W["pnl_per_volume"] * pnl_per_volume +
                 W["volume_activity"] * vol_activity +
                 W["trade_sweetspot"] * sweet) * 100
        v["score"] = score

    valid.sort(key=lambda x: -x["score"])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["rank", "handle", "address", "score", "pnl", "trades",
                    "volume", "pnl_trade", "pnl_vol"])
        for i, v in enumerate(valid[:top], 1):
            w.writerow([i, v["row"]["userHandle"], v["row"]["address"],
                        f"{v['score']:.1f}", f"{v['pnl']:.0f}", v["trades"],
                        f"{v['vol']:.0f}", f"{v['pnl_t']:.2f}", f"{v['pnl_v']:.4f}"])

    print(f"Wallet dengan data: {n} | Top {top} disimpan ke {OUT}\n")
    print(f"{'#':>2} {'handle':<18} {'skor':>6} {'PnL':>10} {'trades':>7} {'PnL/trade':>10}")
    for i, v in enumerate(valid[:20], 1):
        print(f"{i:>2} {v['row']['userHandle'][:18]:<18} {v['score']:>6.1f} "
              f"{v['pnl']:>10,.0f} {v['trades']:>7} {v['pnl_t']:>10,.0f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
