#!/usr/bin/env python
"""journal_suspects.py — deteksi fill phantom di jurnal regime (read-only).

Prinsip (analog guard A snipe-copy): harga SELL dibandingkan dengan MEDIAN
harga token itu sendiri (30 baris sebelumnya). Naik >3x dari median = kandidat
fill palsu (feed/unit salah). Turun tajam TIDAK di-flag (rug 90-100% itu sah).

[10/10] WAJIB sidecar-aware (aturan repo: konsumen jurnal memakai usd_real).
Sebelumnya modul ini menjumlahkan `usd` as-written → phantom 0x385f4f
(ts=1791525401, usd=+235.154,19 → usd_real=0) ikut terhitung sebagai profit.
Sekarang dua kolom selalu ditampilkan: as-written vs usd_real (otoritatif).

Pakai:
  python tools/journal_suspects.py                 # ringkas (raw + sidecar-aware)
  python tools/journal_suspects.py --top 12        # + N baris flag terbesar
  python tools/journal_suspects.py --rows          # + semua baris flag
"""
import argparse
import collections
import os
import statistics as st
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from journal_sidecar import load_corrections, usd_real  # noqa: E402

J = "logs/regime_journal.csv"
UPSIDE = 3.0
LOOKBACK = 30


def scan(path=J, upside=UPSIDE, lookback=LOOKBACK, corr=None):
    import csv
    if corr is None:
        corr = load_corrections()
    hist = collections.defaultdict(list)
    rows = []
    flagged = []
    n_corr = 0

    def num(x):
        try:
            return float(x or 0)
        except Exception:
            return 0.0

    with open(path, encoding="utf-8-sig", errors="ignore") as f:
        for i, r in enumerate(csv.DictReader(f)):
            try:
                px = float(r.get("price") or 0)
            except Exception:
                px = 0.0
            tok = (r.get("token") or "").strip()
            ts = r.get("ts")
            usd_raw = num(r.get("usd"))
            usd_cor = usd_real(corr, ts, tok, usd_raw)
            if usd_cor != usd_raw:
                n_corr += 1
            if px > 0 and tok:
                if len(hist[tok]) >= 5:
                    med = st.median(hist[tok][-lookback:])
                    if med > 0 and px / med > upside:
                        flagged.append({
                            "row": i, "token": tok, "sym": r.get("symbol"),
                            "px": px, "med": med, "ratio": px / med,
                            "usd": usd_raw, "usd_real": usd_cor,
                            "corrected": usd_cor != usd_raw,
                            "ts": ts, "regime": r.get("regime"),
                            "kind": r.get("event_kind"),
                        })
                hist[tok].append(px)
            rows.append(r)

    def num2(x):
        try:
            return float(x or 0)
        except Exception:
            return 0.0

    sells = [r for r in rows if (r.get("event_kind") or "") == "SELL"]
    tot = sum(num2(r.get("usd")) for r in sells)
    tot_real = sum(usd_real(corr, r.get("ts"), (r.get("token") or ""), num2(r.get("usd")))
                   for r in sells)
    fs = [f for f in flagged if f["kind"] == "SELL"]
    sus = sum(f["usd"] for f in fs)
    sus_real = sum(f["usd_real"] for f in fs)
    return {"n_sell": len(sells), "total": tot, "total_real": tot_real,
            "suspect_sum": sus, "suspect_sum_real": sus_real,
            "clean": tot - sus, "clean_real": tot_real - sus_real,
            "n_corrected": n_corr, "flagged": flagged}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--journal", default=J)
    ap.add_argument("--rows", action="store_true")
    ap.add_argument("--top", type=int, default=0)
    ap.add_argument("--upside", type=float, default=UPSIDE)
    a = ap.parse_args()
    d = scan(a.journal, a.upside)
    print("SELL baris=%d | Sigma usd as-written=%+.2f | Sigma usd_real=%+.2f"
          % (d["n_sell"], d["total"], d["total_real"]))
    print("koreksi sidecar terpakai di baris: %d" % d["n_corrected"])
    print("flag >%.1fx median token: %d baris | Sigma as-written %+.2f | usd_real %+.2f"
          % (a.upside, len(d["flagged"]), d["suspect_sum"], d["suspect_sum_real"]))
    print("BERSIH (tanpa flag)        : as-written %+.2f | usd_real %+.2f"
          % (d["clean"], d["clean_real"]))
    sel = [f for f in d["flagged"] if f["kind"] == "SELL"]
    if a.rows or a.top:
        show = sorted(sel, key=lambda f: -abs(f["usd"]))[:a.top] if a.top and not a.rows else sel
        for f in show:
            print("  row=%d %s px=%.8g med=%.8g ratio=%.1fx usd=%+.2f usd_real=%+.2f%s ts=%s %s"
                  % (f["row"], f["sym"], f["px"], f["med"], f["ratio"], f["usd"],
                     f["usd_real"], " [KOREKSI]" if f["corrected"] else "",
                     f["ts"], f["regime"]))


if __name__ == "__main__":
    main()
