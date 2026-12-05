"""Parameter tuning cepat — sweep param paling sensitif pada data/pools/*.csv.

Sweep 1-parameter (grid) utk melihat kombinasi mana yg terbaik pada sampel
yang ADA. JANGAN overfit — ini hanya eksplorasi arah, bukan final.
"""
from __future__ import annotations

import glob
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from trenches.config import TrenchesConfig
from trenches.candlefeed import load_ohlcv_csv
from trenches.backtest import replay

POOLS = sorted(glob.glob(str(Path(__file__).resolve().parent.parent / "data" / "pools" / "*.csv")))


def run(cfg: TrenchesConfig):
    total_pnl = 0.0
    wins = losses = trades = 0
    for p in POOLS:
        snaps = load_ohlcv_csv(p)
        if not snaps:
            continue
        res = replay(p.split("/")[-1][:14], snaps, cfg)
        pnl = res.paper["realized_pnl_usd"]
        buys = sum(1 for e in res.events if e.kind.name == "BUY_TRANCHE")
        if buys > 0:
            trades += 1
            if pnl > 0:
                wins += 1
            elif pnl < 0:
                losses += 1
        total_pnl += pnl
    return total_pnl, wins, losses, trades


def main() -> int:
    base = TrenchesConfig()
    print(f"Pool: {len(POOLS)} | BASELINE")
    base_pnl, w, l, t = run(base)
    print(f"  total_pnl=${base_pnl:,.2f} | win={w} loss={l} trades={t}\n")

    sweeps = [
        ("reclaim_confirm_bars", [1, 2, 3, 4]),
        ("absorb_bars", [3, 4, 5, 6, 7, 8]),
        ("pump_pct", [50, 75, 100, 150, 200]),
        ("pump_volume_mult", [1.5, 2.0, 3.0, 4.0]),
        ("reclaim_volume_mult", [1.2, 1.5, 2.0, 2.5]),
        ("retrace_pct", [20, 25, 30, 40, 50]),
        ("min_checklist_score", [1, 2, 3]),
        ("max_holder_drop_pct", [15, 25, 40]),
    ]

    for field, values in sweeps:
        print(f"=== {field} (default {getattr(base, field)}) ===")
        for v in values:
            cfg = TrenchesConfig.from_settings(**{field: v})
            pnl, w, l, t = run(cfg)
            mark = ""
            if pnl > base_pnl and t > 0:
                mark = "  <-- LEBIH BAIK"
            print(f"  {field}={v:<5} pnl=${pnl:>9,.2f} win={w} loss={l} trades={t}{mark}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
