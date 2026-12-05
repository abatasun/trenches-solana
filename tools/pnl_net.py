# -*- coding: utf-8 -*-
"""pnl_net.py — biaya + PnL NETO jurnal regime (read-only, sidecar-aware).

Latar (audit presisi 10/10, temuan #5): kolom `usd` di jurnal = PnL BRUTO
(engine.py: usd = capital × outcome_pct/100) — biaya entry/exit TIDAK
dikurangkan. Kolom `entry_cost_pct` & `exit_cost_pct` sudah dicatat engine per
baris SELL (estimate_cost_pct, engine.py:91), jadi neto bisa dihitung dari data
yang ada — bukan konstanta tebakan.

    net_usd = usd_real − CAPITAL × (entry_cost_pct + exit_cost_pct)/100

Fallback: bila baris tidak punya ec/xc (baris legacy sebelum kolom ada), pakai
FALLBACK_RT_PCT = 3,5% = fee 25bps×2 + slip 150bps×2 — definisi resmi fleet
(src/trenches/config.py round_trip_cost_pct). Baris fallback DIHITUNG terpisah
(`n_fallback`) supaya bisa diaudit, tidak dicampur diam-diam.

Pakai:
  python tools/pnl_net.py                  # ringkas total + biaya
  python tools/pnl_net.py --monthly        # + pecah per bulan
  python tools/pnl_net.py --regime         # + pecah per lane regime
"""
from __future__ import annotations

import argparse
import collections
import csv
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from journal_sidecar import load_corrections, usd_real  # noqa: E402

CAPITAL = 1000.0
FALLBACK_RT_PCT = 3.5     # fee 25bps×2 + slippage 150bps×2 (src/trenches/config.py)
JOURNAL = "logs/regime_journal.csv"


def _f(v):
    try:
        x = float(v)
        return x
    except (TypeError, ValueError):
        return None


def cost_pct_of(row) -> tuple[float, bool]:
    """(cost_pct, fallback?) — jumlah ec+xc; fallback bila keduanya kosong."""
    ec = _f(row.get("entry_cost_pct"))
    xc = _f(row.get("exit_cost_pct"))
    if ec is None and xc is None:
        return FALLBACK_RT_PCT, True
    return (ec or 0.0) + (xc or 0.0), False


def net_of(usd_real: float, cost_pct: float, capital: float | None = None) -> float:
    """PnL neto = bruto − biaya all-in (dolar).

    [FIX 26/10] basis biaya = |usd| posisi (tier K104: lot $10/$100/$1.000),
    BUKAN CAPITAL $1.000 tetap — baris lot $10 dulu didakwa biaya $35/$1000
    (kasus 0xdce5c6: usd −$0,36 didakwa biaya −$0,35 → Σ net riwayat −$201
    vs bruto −$52). capital eksplisit tetap didukung utk caller lama."""
    base = abs(usd_real) if capital is None else capital
    return usd_real - base * cost_pct / 100.0


def scan(path: str = JOURNAL, corr=None) -> dict:
    if corr is None:
        corr = load_corrections()
    n = 0
    gross = cost = net = 0.0
    n_fb = 0
    n_degen = 0
    by_m = collections.defaultdict(lambda: {"n": 0, "gross": 0.0, "cost": 0.0, "net": 0.0})
    by_r = collections.defaultdict(lambda: {"n": 0, "gross": 0.0, "cost": 0.0, "net": 0.0})
    with open(path, encoding="utf-8-sig", errors="ignore") as f:
        for r in csv.DictReader(f):
            if (r.get("event_kind") or "") != "SELL":
                continue
            if not (r.get("outcome_pct") or "").strip():
                n_degen += 1          # SELL tanpa outcome = baris cacat
                continue
            try:
                if abs(float(r.get("outcome_pct"))) > 10000.0:
                    continue          # outlier K71e parity
            except ValueError:
                n_degen += 1
                continue
            usd = _f(r.get("usd")) or 0.0
            usd = float(usd_real(corr, r.get("ts"), r.get("token") or "", usd))
            cp, fb = cost_pct_of(r)
            cu = CAPITAL * cp / 100.0
            nu = usd - cu
            n += 1
            n_fb += 1 if fb else 0
            gross += usd
            cost += cu
            net += nu
            ts = _f(r.get("ts"))
            key = (datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m")
                   if ts else "?")
            for d, k in ((by_m, key), (by_r, r.get("regime") or "?")):
                d[k]["n"] += 1
                d[k]["gross"] += usd
                d[k]["cost"] += cu
                d[k]["net"] += nu
    return {"n": n, "gross": gross, "cost": cost, "net": net,
            "n_fallback": n_fb, "n_degenerate": n_degen,
            "by_month": dict(sorted(by_m.items())),
            "by_regime": dict(by_r)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--journal", default=JOURNAL)
    ap.add_argument("--monthly", action="store_true")
    ap.add_argument("--regime", action="store_true")
    a = ap.parse_args()
    d = scan(a.journal)
    print("n=%d | bruto %+.2f$ | biaya -%.2f$ | NETO %+.2f$ | baris fallback %d (%.1f%%)"
          " | cacat %d"
          % (d["n"], d["gross"], d["cost"], d["net"], d["n_fallback"],
             100.0 * d["n_fallback"] / d["n"] if d["n"] else 0.0,
             d["n_degenerate"]))
    if a.monthly:
        print("\n-- per bulan (UTC) --")
        for k, v in d["by_month"].items():
            print("  %s n=%3d bruto %+10.2f$ biaya %8.2f$ neto %+10.2f$"
                  % (k, v["n"], v["gross"], v["cost"], v["net"]))
    if a.regime:
        print("\n-- per lane (regime) --")
        for k, v in sorted(d["by_regime"].items(), key=lambda x: x[1]["net"]):
            print("  %-14s n=%3d bruto %+10.2f$ biaya %8.2f$ neto %+10.2f$"
                  % (k, v["n"], v["gross"], v["cost"], v["net"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
