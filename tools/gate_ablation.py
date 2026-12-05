"""gate_ablation.py — READ-ONLY: ablasi gate K90/K91/K92 pada jurnal historis.

Metode: pasangan BUY->SELL (entry-based, tanpa look-ahead). Fitur dibaca dari baris
BUY (mcap_usd, holders_delta, vol_ratio) + jam entry lokal. Semantik gate ditiru persis,
termasuk FAIL-OPEN saat fitur kosong. Output dipisah per bulan (split-waktu Sep/Okt).
"""
import csv
import datetime as dt
from collections import defaultdict

try:                                                     # loader sidecar bersama
    from journal_sidecar import load_corrections, usd_real
except ImportError:                                      # dijalankan dari repo root / pytest
    import os as _os
    import sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    from journal_sidecar import load_corrections, usd_real

P = "D:/bots/trenches-playbook-bot/logs/regime_journal.csv"
MIN_MCAP = 1_000_000.0
D_MIN_VOL = 1.0
NIGHT_START, NIGHT_END = 22, 7


def fnum(s):
    try:
        return float(s)
    except Exception:                                   # noqa: BLE001
        return None


def load():
    corr = load_corrections()                            # KOREKSI 09/10: usd -> usd_real
    rows = list(csv.DictReader(open(P, encoding="utf-8-sig")))
    by = defaultdict(list)
    for r in rows:
        by[r["token"]].append(r)
    tr = []
    for tok, ev in by.items():
        bs = sorted([e for e in ev if e["event_kind"] == "BUY"],
                    key=lambda x: int(x["ts"]))
        ss = sorted([e for e in ev if e["event_kind"] == "SELL"],
                    key=lambda x: int(x["ts"]))
        if len(bs) != len(ss):
            continue                                    # hanya posisi tuntas
        for s in ss:
            ts = int(s["ts"])
            prior = [b for b in bs if int(b["ts"]) < ts]
            if not prior:
                continue
            b = prior[-1]
            et = int(b["ts"])
            tsd = dt.datetime.fromtimestamp(et)
            tr.append({"tok": tok[:16], "sym": b["symbol"], "lane": b["regime"],
                       "h": tsd.hour, "mon": tsd.strftime("%Y-%m"),
                       "out": fnum(s["outcome_pct"]) or 0.0,
                       "usd": usd_real(corr, ts, tok, fnum(s["usd"]) or 0.0),
                       "mcap": fnum(b.get("mcap_usd")),
                       "dh": fnum(b.get("holders_delta")),
                       "vr": fnum(b.get("vol_ratio"))})
    return tr


def k90(t):
    if t["lane"] != "C_POSTPUMP":
        return False
    if t["mcap"] is not None and t["mcap"] < MIN_MCAP:
        return True
    if t["dh"] is not None and t["dh"] <= 0:
        return True
    return False


def k91(t):
    if t["lane"] != "D_MIGRATED":
        return False
    if t["vr"] is not None and t["vr"] < D_MIN_VOL:
        return True
    if t["h"] >= NIGHT_START or t["h"] < NIGHT_END:
        return True
    return False


def k92(t):
    return t["lane"] == "C_POSTPUMP" and (t["h"] >= NIGHT_START
                                          or t["h"] < NIGHT_END)


def met(g):
    n = len(g)
    if not n:
        return "n=0"
    w = [x["usd"] for x in g if x["usd"] > 0]
    l = [x["usd"] for x in g if x["usd"] <= 0]
    gp, gl = sum(w), abs(sum(l))
    return "n=%-4d WR=%3.0f%% PF=%.2f PnL=$%+8.0f" % (
        n, 100 * len(w) / n, (gp / gl if gl else 99.0),
        sum(x["usd"] for x in g))


VAR = {"SEMUA (tanpa gate)": lambda t: False,
       "K90 saja (C)": k90,
       "K91 saja (D)": k91,
       "K92 saja (C night)": k92,
       "K90+K91+K92 (live)": lambda t: k90(t) or k91(t) or k92(t)}


def main():
    tr = load()
    print("total trade (paired): %d" % len(tr))
    for mon in ("2026-09", "2026-10", "SEMUA"):
        sub = [t for t in tr if mon == "SEMUA" or t["mon"] == mon]
        print("\n=== %s (%d trade) ===" % (mon, len(sub)))
        for name, blk in VAR.items():
            kept = [t for t in sub if not blk(t)]
            drop = [t for t in sub if blk(t)]
            print("  %-20s KEPT  %s" % (name, met(kept)))
            if drop:
                print("  %-20s BLOCK %s" % ("", met(drop)))
    print("\n=== pisah: NIGHT vs KUALITAS (SEMUA) ===")
    night = lambda t: (t["h"] >= NIGHT_START or t["h"] < NIGHT_END)
    kval = lambda t: k90(t) or (t["lane"] == "D_MIGRATED"
                                and t["vr"] is not None and t["vr"] < D_MIN_VOL)
    for name, pred in (("night saja", night), ("kualitas saja (mcap/vol/dh)", kval)):
        kept = [t for t in tr if not pred(t)]
        drop = [t for t in tr if pred(t)]
        print("  %-24s KEPT  %s" % (name, met(kept)))
        print("  %-24s BLOCK %s" % ("", met(drop)))


if __name__ == "__main__":
    main()
