# -*- coding: utf-8 -*-
"""tools/ind_entry_oos.py — K185 (16/11): analyzer OOS kandidat GATE ENTRY flow ala mage.

Sumber ide: tweet @magersih (16/11) poin 2 — "volume leading, price lagging;
akselerasi turun <0,5x = flow menyusit". Dipakai sebagai kandidat gate ENTRY
(jangan masuk saat flow sudah ambruk), sisi cermin dari K183 (exit).

Pertanyaan yang dijawab (counterfactual, bukan klaim):
  "Kalau BUY yang HISTORIS diblok karena flow lemah, hasilnya lebih baik?"

Data: logs/regime_journal.csv — baris BUY membawa vol_ratio (bar 4h saat
keputusan entry, sudah close saat dipakai = tanpa look-ahead) + regime +
jam entry. Outcome dari SELL nyata berpasangan (pola gate_ablation.py).
usd memakai sidecar koreksi otoritatif (journal_sidecar.usd_real).

Kandidat aturan (semua dari fitur yang SUDAH ada di baris BUY — nol API baru):
  EF1 vol-collapse  : vol_ratio < 0.5                       (mirror FF2)
  EF2 vol-weak      : vol_ratio < 0.8
  EF3 mage-flow     : vol_ratio < 0.5 DAN jam 15-16 UTC      (poin 2 + poin 1)

Kontrol:
  - SEMUA BUY (baseline, tanpa gate)
  - Kelompok non-candidate ( complementary set tiap aturan )

Vonis bukti (doctrine): OOS split-waktu per bulan (2026-09 vs 2026-10+), n
dilaporkan apa adanya, tanda harus konsisten antar periode baru layak naik
ke gate sungguhan. Baca-saja: tidak mengubah state/jurnal/keputusan.

Pakai: python tools/ind_entry_oos.py
"""
from __future__ import annotations

import csv
import datetime as dt
import os
import statistics as stx
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from journal_sidecar import load_corrections, usd_real  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
JOURNAL = os.path.join(ROOT, "logs", "regime_journal.csv")


def _f(x):
    try:
        v = float(x)
        return v if v == v else None
    except Exception:
        return None


def load_trades(path=JOURNAL):
    """Pasangan BUY->SELL (entry-based, tanpa look-ahead) ala gate_ablation.
    Fitur flow dibaca dari baris BUY saat keputusan (bar 4h sudah close)."""
    corr = load_corrections()
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig", errors="ignore")))
    buys, sells = {}, {}
    for r in rows:
        kind = r.get("event_kind") or ""
        tok = r.get("token") or ""
        if kind == "BUY":
            buys.setdefault(tok, []).append(r)
        elif kind == "SELL":
            sells.setdefault(tok, []).append(r)
    tr = []
    for tok, bs in buys.items():
        ss = sells.get(tok, [])
        if not ss:
            continue
        ss = sorted(ss, key=lambda x: _f(x.get("ts")) or 0)
        for b in bs:
            bts = _f(b.get("ts"))
            if bts is None:
                continue
            nxt = [s for s in ss if (_f(s.get("ts")) or 0) >= bts]
            if not nxt:
                continue
            s = nxt[0]
            vr = _f(b.get("vol_ratio"))
            d = dt.datetime.fromtimestamp(bts)
            tr.append({
                "tok": tok[:16], "sym": b.get("symbol") or "", "lane": b.get("regime") or "",
                "h": d.hour, "mon": d.strftime("%Y-%m"), "bts": bts,
                "out_pct": _f(s.get("outcome_pct")) or 0.0,
                "usd": usd_real(corr, _f(s.get("ts")) or 0, tok, _f(s.get("usd")) or 0.0),
                "vr": vr,
            })
    tr.sort(key=lambda t: t["bts"])
    return tr


def ef1(t):
    return t["vr"] is not None and t["vr"] < 0.5


def ef2(t):
    return t["vr"] is not None and t["vr"] < 0.8


def ef3(t):
    return ef1(t) and (15 <= t["h"] < 17)


RULES = ("EF1", "EF2", "EF3")
RULE_FN = {"EF1": ef1, "EF2": ef2, "EF3": ef3}


def _stat(g):
    n = len(g)
    if not n:
        return "n=0"
    usd = [t["usd"] for t in g]
    w = [x for x in usd if x > 0]
    gl = abs(sum(x for x in usd if x <= 0))
    pf = (sum(w) / gl) if gl else 99.0
    wr = 100.0 * len(w) / n
    avg = stx.mean(usd)
    return ("n=%-4d WR=%3.0f%% PF=%.2f Σ$%+8.0f avg$%+6.1f" % (n, wr, pf, sum(usd), avg))


def _split(tr):
    """Split-waktu di tengah ts paired (pola K183 ind_exit_oos): TRAIN = < median,
    OOS = >= median. Fair utk sampel yang ekor belakangnya belum close."""
    ts = sorted(t["bts"] for t in tr)
    cut = ts[len(ts) // 2]
    trn = [t for t in tr if t["bts"] < cut]
    oos = [t for t in tr if t["bts"] >= cut]
    return trn, oos, cut


def main():
    tr = load_trades()
    print("=== IND-ENTRY OOS REPORT — K185 (16/11, gate entry flow ala @magersih) ===")
    print("pasangan BUY->SELL: %d (usd via sidecar koreksi)" % len(tr))
    if not tr:
        print("jurnal kosong/tidak terbaca.")
        return 0
    bulan = sorted({t["mon"] for t in tr})
    print("rentang: %s s/d %s" % (bulan[0], bulan[-1]))
    vr_ok = [t for t in tr if t["vr"] is not None]
    print("BUY dgn vol_ratio terisi: %d/%d" % (len(vr_ok), len(tr)))

    print("\n-- kandidat: kelompok yang AKAN DIBLOK aturan --")
    for rule in RULES:
        fn = RULE_FN[rule]
        blk = [t for t in tr if fn(t)]
        kep = [t for t in tr if not fn(t)]
        print("  %s  BLOCK %s" % (rule, _stat(blk)))
        print("  %s  KEEP  %s" % (rule, _stat(kep)))
    print("  %-4s BLOCK %s" % ("BASE", _stat(tr)))

    trn, oos, cut = _split(tr)
    print("\n-- OOS split-waktu (potong median %s) --"
          % dt.datetime.fromtimestamp(cut).strftime("%d/%m %H:%M"))
    warn = []
    for rule in RULES:
        fn = RULE_FN[rule]
        row = []
        for label, grp in (("TRAIN", trn), ("OOS", oos)):
            blk = [t for t in grp if fn(t)]
            row.append("%s %s" % (label, _stat(blk)))
        print("  %s  %s | %s" % (rule, row[0], row[1]))
    n_tr = sum(1 for t in trn if RULE_FN["EF1"](t))
    n_oo = sum(1 for t in oos if RULE_FN["EF1"](t))
    if n_tr < 10 or n_oo < 10:
        warn.append("n<10 per sisi (EF1) -> BELUM boleh disimpulkan")
    print("  [WARN] %s" % "; ".join(warn) if warn else
          "  Catatan: baru sah dipakai kalau tanda BLOCK vs KEEP sama di TRAIN & OOS.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
