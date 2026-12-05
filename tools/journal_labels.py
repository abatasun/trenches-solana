# -*- coding: utf-8 -*-
"""[K99 14/10] Audit LABEL exit jurnal: label manusia di `msg` vs realisasi nyata.

Kenapa ada: 343 dari 395 baris ber-label "TP" (pra K-P4 13/10 22:47) realisasinya
<20% — artinya label teks BUKAN klasifikasi trade. Analisis yang mengelompokkan
dari string msg bisa salah total (kasus 14/10: bucket biaya entry salah karena
waktu keputusan dipakai ts SELL).

Alat ini memakai label MESIN kanonik `src/regime/labels.py` (satu sumber kebenaran,
dipakai juga oleh engine saat menulis kolom `exit_reason`). Read-only, tanpa
jaringan. Bekerja di SEMUA snapshot jurnal (baris lama tanpa kolom `exit_reason`
tetap diklasifikasi dari msg).

Pemakaian:
  python tools/journal_labels.py                 # seluruh jurnal
  python tools/journal_labels.py --since 7       # 7 hari terakhir
  python tools/journal_labels.py --misses        # detail baris label menyesatkan
  python tools/journal_labels.py --quiet         # diam bila n=0 (utk cron)
"""
from __future__ import annotations

import argparse
import csv
import statistics as st
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

WIB = timezone(timedelta(hours=7))
JOURNAL_DEF = ROOT / "logs" / "regime_journal.csv"
# K-P4 (deploy 13/10 22:47 WIB): exit intra-bar fill di level. Label "TP" sebelum
# tanggal ini mayoritas tidak nyata (fill jauh di bawah level).
KP4_WIB = datetime(2026, 10, 13, 22, 47, tzinfo=WIB)
TOL_PP = 10.0

try:
    from regime import labels as L
except Exception as _e:                                     # pragma: no cover
    print("GAGAL impor regime.labels:", _e, file=sys.stderr)
    raise SystemExit(2)


def _f(x):
    try:
        return float(x) if x not in (None, "") else None
    except Exception:
        return None


def _load(path, since_days=None):
    rows = []
    cut = None
    if since_days:
        cut = datetime.now(WIB) - timedelta(days=since_days)
    with open(path, encoding="utf-8-sig", errors="ignore", newline="") as f:
        for r in csv.DictReader(f):
            if (r.get("event_kind") or "").upper() != "SELL":
                continue
            ts = _f(r.get("ts"))
            if cut is not None and ts is not None:
                if datetime.fromtimestamp(ts, WIB) < cut:
                    continue
            rows.append(r)
    return rows


def _summarize(rows):
    agg = {}
    for r in rows:
        msg = r.get("msg") or ""
        code = (r.get("exit_reason") or "").strip() or L.classify_exit_reason(msg)
        code = code or L.OTHER
        o = _f(r.get("outcome_pct"))
        u = _f(r.get("usd"))
        nom = L.nominal_label_pct(msg, code) if code in L.LEVEL_CODES else None
        gap = L.label_gap_pp(o, nom)
        a = agg.setdefault(code, {"n": 0, "outs": [], "usd": 0.0, "gaps": [],
                                  "miss": 0, "win": 0})
        a["n"] += 1
        if o is not None:
            a["outs"].append(o)
            if o > 0:
                a["win"] += 1
        if u is not None:
            a["usd"] += u
        if gap is not None:
            a["gaps"].append(gap)
            if abs(gap) > TOL_PP:
                a["miss"] += 1
    return agg


def _fmt_row(code, a):
    n = a["n"]
    med = st.median(a["outs"]) if a["outs"] else float("nan")
    wr = (100.0 * a["win"] / len(a["outs"])) if a["outs"] else float("nan")
    gmed = st.median(a["gaps"]) if a["gaps"] else None
    gtxt = f"{gmed:+7.1f}" if gmed is not None else "      -"
    mtxt = f"{a['miss']:3d}/{len(a['gaps']):<3d}" if a["gaps"] else "  0/0  "
    return (f"  {code:<11} n={n:<5d} med={med:+7.2f}%  WR={wr:5.1f}%  "
            f"Σ${a['usd']:+9.2f}  gap_med={gtxt}  menyesatkan={mtxt}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--journal", default=str(JOURNAL_DEF))
    ap.add_argument("--since", type=float, default=None,
                    help="hanya N hari terakhir (default: seluruh file)")
    ap.add_argument("--misses", action="store_true", help="tampilkan baris menyesatkan")
    ap.add_argument("--quiet", action="store_true", help="diam bila n=0")
    args = ap.parse_args()

    rows = _load(Path(args.journal), args.since)
    if not rows:
        if not args.quiet:
            print("[journal-labels] tidak ada baris SELL pada rentang ini")
        return 0

    print(f"[journal-labels] SELL n={len(rows)}"
          + (f" (since {args.since:g} hari)" if args.since else " (seluruh jurnal)"))

    # 1) era: label "TP" pra-K-P4 memang menyesatkan (jujur ditampilkan)
    mis = []
    pre_tp = pre_tp_mis = post_tp = post_tp_mis = 0
    for r in rows:
        msg = r.get("msg") or ""
        o = _f(r.get("outcome_pct"))
        ts = _f(r.get("ts"))
        when = datetime.fromtimestamp(ts, WIB) if ts else None
        code = (r.get("exit_reason") or "").strip() or L.classify_exit_reason(msg)
        nom = L.nominal_label_pct(msg, code) if code in L.LEVEL_CODES else None
        gap = L.label_gap_pp(o, nom)
        bad = L.is_misleading(o, nom, TOL_PP, code)
        if code == L.TP:
            if when and when < KP4_WIB:
                pre_tp += 1
                pre_tp_mis += 1 if bad else 0
            else:
                post_tp += 1
                post_tp_mis += 1 if bad else 0
        if bad:
            mis.append((r, code, gap))
    print(f"  era: pra-K-P4 (sebelum {KP4_WIB:%d/%m %H:%M} WIB) TP n={pre_tp} "
          f"menyesatkan={pre_tp_mis} | sesudahnya TP n={post_tp} menyesatkan={post_tp_mis}")

    # 2) sebaran label mesin + realisasi
    print("  sebaran exit_reason (label MESIN dari regime.labels; gap hanya utk kode ber-LEVEL):")
    agg = _summarize(rows)
    for code in list(L.CODES) + [c for c in sorted(agg) if c not in L.CODES]:
        if code in agg:
            print(_fmt_row(code, agg[code]))
    tak = sum(1 for r in rows if not L.classify_exit_reason(r.get("msg") or ""))
    print(f"  msg kosong/tak terklasifikasi: {tak} "
          f"({100.0 * tak / len(rows):.1f}%)")

    # 3) kolom higiene terisi?
    def _fill(col):
        if col not in (rows[0].keys() if rows else []):
            return "kolom tidak ada"
        k = sum(1 for r in rows if (r.get(col) or "").strip())
        return f"{k}/{len(rows)} ({100.0 * k / len(rows):.1f}%)"
    print(f"  entry_ctx_json terisi: {_fill('entry_ctx_json')} | "
          f"exit_reason terisi: {_fill('exit_reason')}")

    if args.misses:
        mis.sort(key=lambda x: -abs(x[2]))
        print("  baris label menyesatkan (|gap| > %.0f pp), terbesar dulu:" % TOL_PP)
        for r, code, gap in mis[:10]:
            ts = _f(r.get("ts"))
            when = f"{datetime.fromtimestamp(ts, WIB):%d/%m %H:%M}" if ts else "?"
            print(f"    {when} {code:<11} real={_f(r.get('outcome_pct')):+7.2f}% "
                  f"gap={gap:+7.1f}pp  {(r.get('msg') or '')[:60]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
