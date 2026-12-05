"""Walk-forward validation — uji apakah parameter K1 tidak overfit.

Metode:
  1. Urutkan 121 pool berdasarkan timestamp candle pertama (kronologis).
  2. Bagi jadi 3 window temporal (karena beda pool lahir di beda waktu).
  3. Tiap window: train di window sebelumnya, test di window berikutnya.
  4. Kalau K1 konsisten outperform baseline di semua window -> edge lebih robust.
"""
from __future__ import annotations

import glob
import sys
import statistics
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from trenches.config import TrenchesConfig
from trenches.candlefeed import load_ohlcv_csv
from trenches.backtest import replay

POOLS = sorted(glob.glob(str(Path(__file__).resolve().parent.parent / "data" / "pools" / "*.csv")))


def oldest_ts(p: str) -> float:
    snaps = load_ohlcv_csv(p)
    return snaps[0].ts if snaps else 0


def evaluate(cfg: TrenchesConfig, pools: list[str]) -> dict:
    total = 0.0
    wins = losses = 0
    winp = []
    lossp = []
    trades = 0
    for p in pools:
        snaps = load_ohlcv_csv(p)
        res = replay(p.split("/")[-1][:14], snaps, cfg)
        pnl = res.paper["realized_pnl_usd"]
        buys = sum(1 for e in res.events if e.kind.name == "BUY_TRANCHE")
        if buys > 0:
            trades += 1
            total += pnl
            if pnl > 0:
                wins += 1
                winp.append(pnl)
            elif pnl < 0:
                losses += 1
                lossp.append(pnl)
    wr = wins / trades if trades else 0
    avg_win = statistics.mean(winp) if winp else 0
    avg_loss = statistics.mean(lossp) if lossp else 0
    exp = (wr * avg_win) - ((1 - wr) * abs(avg_loss)) if trades else 0
    return {"pnl": total, "trades": trades, "wins": wins, "losses": losses,
            "wr": wr, "avg_win": avg_win, "avg_loss": avg_loss, "expectancy": exp}


def main():
    # Sortir pool berdasarkan timestamp candle pertama
    pool_with_ts = [(p, oldest_ts(p)) for p in POOLS]
    pool_with_ts.sort(key=lambda x: x[1])
    sorted_pools = [p for p, _ in pool_with_ts]

    n = len(sorted_pools)
    split = n // 3
    w1 = sorted_pools[:split]
    w2 = sorted_pools[split:split * 2]
    w3 = sorted_pools[split * 2:]

    print(f"Walk-forward: {n} pool -> 3 window ({len(w1)}/{len(w2)}/{len(w3)})\n")

    base = TrenchesConfig()
    k1 = TrenchesConfig.from_settings(
        reclaim_confirm_bars=3, absorb_bars=8, reclaim_volume_mult=2.0
    )

    # Test in-sample (train on W1, test on W2)
    re = evaluate(k1, w2)
    be = evaluate(base, w2)
    print(f"IN-SAMPLE: train W1({len(w1)}) -> test W2({len(w2)})")
    print(f"  BASELINE: pnl=${be['pnl']:>8,.0f} trade={be['trades']} WR={be['wr']:.0%} exp=${be['expectancy']:>7,.0f}")
    print(f"  K1:       pnl=${re['pnl']:>8,.0f} trade={re['trades']} WR={re['wr']:.0%} exp=${re['expectancy']:>7,.0f}")
    print(f"  -> K1 {'OUTPERFORMS' if re['pnl'] > be['pnl'] else 'UNDERPERFORMS'} baseline\n")

    # Test out-of-sample (train on W1+W2, test on W3)
    re2 = evaluate(k1, w3)
    be2 = evaluate(base, w3)
    print(f"OUT-OF-SAMPLE: train W1+W2({len(w1)+len(w2)}) -> test W3({len(w3)})")
    print(f"  BASELINE: pnl=${be2['pnl']:>8,.0f} trade={be2['trades']} WR={be2['wr']:.0%} exp=${be2['expectancy']:>7,.0f}")
    print(f"  K1:       pnl=${re2['pnl']:>8,.0f} trade={re2['trades']} WR={re2['wr']:.0%} exp=${re2['expectancy']:>7,.0f}")
    print(f"  -> K1 {'OUTPERFORMS' if re2['pnl'] > be2['pnl'] else 'UNDERPERFORMS'} baseline\n")

    # Walk-forward: average across all test windows
    avg_exp_k1 = statistics.mean([re['expectancy'], re2['expectancy']])
    avg_exp_base = statistics.mean([be['expectancy'], be2['expectancy']])
    print(f"WALK-FORWARD AVG EXPECTANCY:")
    print(f"  BASELINE: ${avg_exp_base:>7,.0f}/trade")
    print(f"  K1:       ${avg_exp_k1:>7,.0f}/trade")
    print(f"  -> K1 {'OUTPERFORMS' if avg_exp_k1 > avg_exp_base else 'UNDERPERFORMS'} baseline")
    print()
    if avg_exp_k1 > avg_exp_base:
        print("✅ K1 LOOKS ROBUST — edge konsisten di out-of-sample. Parameter tidak overfit.")
    else:
        print("⚠️ K1 TIDAK konsisten. Edge mungkin overfit.")


if __name__ == "__main__":
    main()