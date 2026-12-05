# -*- coding: utf-8 -*-
"""Re-eval OOS R1 (cap impact entry) — JURNAL-WIDE, sidecar-aware, satu perintah.

Dipakai untuk cron re-eval + verifikasi berkala setelah deploy cap
`max_impact_pct = 1.1` (≡ ec <= 2,5%).

Metode: ambang T dipilih di Sept (in-sample), diuji di Okt (OOS). PnL diambil
dari `tg_bot.closed_trades(...)` → SUDAH menghormati sidecar koreksi
(usd_real), jadi artefak K96 (0x385f4f ~$235k) tidak mengontaminasi Okt.

Verdict otomatis (tie ke keputusan 10/10):
  - OOS n < 60            → DAYA UJI BELUM CUKUP (tahan, jangan revert)
  - OOS Δ > 0 (deploy cap) → KONFIRM
  - OOS Δ <= 0            → TOLAK → pertimbangkan rollback (cap 1.1 → 5.0)

Read-only. Pemakaian:
    python tools/ec_oos_split.py
    python tools/ec_oos_split.py --cap-ec 2.5 --split 2026-10-01 --min-oos-n 60
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import os
import pathlib
import re
import statistics as st
import sys
from collections import defaultdict

ROOT = pathlib.Path(__file__).resolve().parent.parent
JOURNAL = ROOT / "logs" / "regime_journal.csv"
TG_DIR = r"D:\regime-tg-bot"


def _load(split: str):
    if TG_DIR not in sys.path:
        sys.path.insert(0, TG_DIR)
    import tg_bot as T  # noqa: N813 — modul viewer TG (punya closed_trades sidecar-aware)

    try:
        rows = list(csv.DictReader(JOURNAL.open(encoding="utf-8-sig", newline="")))
    except OSError as e:
        sys.exit(f"gagal baca jurnal: {e}")
    buys: dict[str, list] = defaultdict(list)
    for r in rows:
        if r.get("event_kind") == "BUY":
            buys[r["token"]].append(r)
    ct = [c for c in T.closed_trades(rows, only_closed=True, include_unfinished=True)
          if not c.get("unfinished")]
    cut = dt.datetime.fromisoformat(split)
    out = []
    for c in ct:
        b = [x for x in buys.get(c["token"], []) if int(x["ts"]) < int(c["ts"])]
        if not b:
            continue
        try:
            ec = float(b[-1].get("entry_cost_pct"))
        except (TypeError, ValueError):
            continue
        out.append(dict(sym=c["symbol"], ts=int(c["ts"]), pnl=float(c["pnl_usd"]),
                        ec=ec, t=dt.datetime.fromtimestamp(c["ts"])))
    ins = [o for o in out if o["t"] < cut]
    oos = [o for o in out if o["t"] >= cut]
    return ins, oos


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="2026-10-01")
    ap.add_argument("--cap-ec", type=float, default=2.5,
                    help="ambang ec yang SEDANG di-deploy (cap 1.1%% ⟺ 2.5%%)")
    ap.add_argument("--min-oos-n", type=int, default=60)
    ap.add_argument("--sweep", default="1.0,1.5,2.0,2.5,3.0,4.0,5.0")
    a = ap.parse_args()

    ins, oos = _load(a.split)
    if not ins or not oos:
        print(f"data kurang: in-sample n={len(ins)} | OOS n={len(oos)}")
        return 0

    def bloc(g):
        if not g:
            return "n=0"
        wr = sum(1 for o in g if o["pnl"] > 0) / len(g) * 100
        return (f"n={len(g):3d} Σ=${sum(o['pnl'] for o in g):+9,.0f} "
                f"WR={wr:4.1f}% avg=${sum(o['pnl'] for o in g)/len(g):+6.0f}")

    print(f"close w/ ec: in-sample n={len(ins)} "
          f"[{min(o['t'] for o in ins):%d/%m}-{max(o['t'] for o in ins):%d/%m}] | "
          f"OOS n={len(oos)} [{min(o['t'] for o in oos):%d/%m}-{max(o['t'] for o in oos):%d/%m}]")
    print(f"\n{'T(ec)':>6} | {'IN-SAMPLE (Sept)':>42} | {'OOS (Okt)':>42}")
    for T in (float(x) for x in a.sweep.split(",")):
        k = [o for o in ins if o["ec"] <= T]
        j = [o for o in oos if o["ec"] <= T]
        print(f"{T:>5.2f}% | {bloc(k):>42} | {bloc(j):>42}")

    base_oos = sum(o["pnl"] for o in oos)
    keep = [o for o in oos if o["ec"] <= a.cap_ec]
    drop = [o for o in oos if o["ec"] > a.cap_ec]
    delta = sum(o["pnl"] for o in keep) - base_oos
    print(f"\n=== VERDICT cap aktif (ec<={a.cap_ec}% ≡ max_impact {(a.cap_ec-0.3)/2:.1f}%) ===")
    print(f"OOS KEEP  {bloc(keep)}")
    print(f"OOS BUANG {bloc(drop)}")
    print(f"OOS baseline (tanpa filter) n={len(oos)} Σ=${base_oos:+,.0f} | Δ filter = ${delta:+,.0f}")
    if len(oos) < a.min_oos_n:
        verdict = f"DAYA UJI BELUM CUKUP (OOS n={len(oos)} < {a.min_oos_n}) → tahan, jangan revert"
    elif delta > 0:
        verdict = "KONFIRM — cap tetap; OOS masih positif"
    else:
        verdict = "TOLAK — OOS non-positif → pertimbangkan rollback (cap 1.1 → 5.0)"
    print(f"VERDICT: {verdict}")

    # laju close/hari (tie-in kill-switch)
    for nm, g in (("in-sample", ins), ("OOS", oos)):
        days = sorted({o["t"].date() for o in g})
        span = max((max(days) - min(days)).days, 1) if days else 1
        print(f"  laju close {nm}: {len(g)/span:.1f}/hari (span {span} hari, {len(days)} hari-aktif)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
