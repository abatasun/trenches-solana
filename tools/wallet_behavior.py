"""Analisis Perilaku Wallet Verified — pelajari keunggulan tiap smart wallet.

Untuk tiap wallet di master_watchlist_verified.csv, ambil stats GMGN:
  - winrate, avg_holding_period, PnL/trade, realized profit
  - distribusi hasil (0x-2x, 2x-5x, >5x) -> deteksi gaya (scalper/holder/moonshot)
  - token_num, total_cost

Lalu klasifikasikan profil & keunggulan tiap wallet, dan ranking mana yang
paling layak di-follow sebagai signal.

Output: data/wallet/behavior_analysis.csv + ranking.
"""
from __future__ import annotations

import csv
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

VERIFIED = ROOT / "data" / "wallet" / "master_watchlist_verified.csv"
OUT = ROOT / "data" / "wallet" / "behavior_analysis.csv"

from trenches.gmgn import _gmgn_cmd


def get_stats(addr: str) -> dict | None:
    try:
        p = subprocess.run([*_gmgn_cmd(), "portfolio", "stats", "--chain", "sol",
                            "--wallet", addr], capture_output=True, text=True, timeout=30)
        if p.returncode != 0:
            return None
        return json.loads(p.stdout)
    except Exception:
        return None


def classify(stats: dict) -> tuple[str, str]:
    """Klasifikasikan profil & keunggulan wallet dari distribusi hasil."""
    ps = stats.get("pnl_stat", {})
    n05 = int(ps.get("pnl_lt_nd5_num", 0))  # loss > 50%
    nd5 = int(ps.get("pnl_nd5_0x_num", 0))  # 0-50% loss
    x2 = int(ps.get("pnl_0x_2x_num", 0))    # 0-2x win
    x5 = int(ps.get("pnl_2x_5x_num", 0))    # 2-5x win
    g5 = int(ps.get("pnl_gt_5x_num", 0))    # >5x win
    total = n05 + nd5 + x2 + x5 + g5

    wr = float(ps.get("winrate", 0) or 0)
    hold = float(ps.get("avg_holding_period", 0) or 0)
    hold_min = hold / 60 if hold else 0

    # Gaya berdasarkan holding period
    if hold_min < 60:
        style = "SCALPER (cepat, <1jam)"
    elif hold_min < 360:
        style = "SWING (jam-an)"
    else:
        style = "HOLDER (harian+)"

    # Keunggulan berdasarkan distribusi
    if g5 >= 2 or x5 >= 3:
        edge = "MOONSHOT HUNTER (cari x5+)"
    elif wr >= 0.5:
        edge = "KONSISTEN (win rate tinggi)"
    elif x2 + x5 + g5 >= total * 0.6:
        edge = "SELEKTIF (mayoritas profit)"
    else:
        edge = "AGRESIF (banyak loss, tapi winner besar)"

    return f"{style} | {edge}", f"{style}|{edge}"


def main() -> int:
    if not VERIFIED.exists():
        print(f"❌ {VERIFIED} tidak ada")
        return 1
    with open(VERIFIED, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    results = []
    for r in rows:
        addr = (r.get("solana_address") or "").strip()
        if not addr:
            continue
        stats = get_stats(addr)
        time.sleep(0.8)
        if not stats:
            continue
        ps = stats.get("pnl_stat", {})
        trades = int(stats.get("buy", 0)) + int(stats.get("sell", 0))
        realized = float(stats.get("realized_profit", 0) or 0)
        pnl_trade = realized / trades if trades else 0
        label, _key = classify(stats)
        results.append({
            "handle": r.get("handle", ""),
            "address": addr,
            "trades": trades,
            "token_num": int(ps.get("token_num", 0)),
            "winrate": f"{float(ps.get('winrate',0) or 0)*100:.0f}%",
            "holding_min": f"{float(ps.get('avg_holding_period',0) or 0)/60:.0f}",
            "realized_pnl": f"{realized:,.0f}",
            "pnl_trade": f"{pnl_trade:.0f}",
            "profile": label,
            "raw_wr": float(ps.get("winrate", 0) or 0),
            "raw_hold_min": float(ps.get("avg_holding_period", 0) or 0) / 60,
            "raw_pnl_trade": pnl_trade,
        })

    results.sort(key=lambda x: x["raw_pnl_trade"], reverse=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        cols = ["handle", "address", "trades", "token_num", "winrate", "holding_min",
                "realized_pnl", "pnl_trade", "profile"]
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in results:
            w.writerow({k: r[k] for k in cols})

    print(f"Wallet dianalisis: {len(results)}\n")
    print(f"{'handle':<18} {'trades':>6} {'WR':>5} {'hold':>6} {'PnL/trade':>9} {'profile'}")
    print("-" * 90)
    for r in results:
        print(f"{r['handle'][:18]:<18} {r['trades']:>6} {r['winrate']:>5} "
              f"{r['holding_min']:>6}m {r['pnl_trade']:>9} {r['profile']}")
    print(f"\nOutput: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
