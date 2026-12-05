# -*- coding: utf-8 -*-
"""_probe_dgate_0411.py — OOS split-waktu gate `vol_ratio>=T` untuk entry D_MIGRATED.
Data: baris SELL D (entry_ctx K99 = kondisi SAAT ENTRY, anti look-ahead). Gate =
counterfactual "BUY hanya bila vol_ratio>=T saat entry" (posisi dgn vol<T dihapus,
sisanya diperhitungkan apa adanya — ESTIMASI jurnal, path-dependence diabaikan).
Split: median-ts D closes -> train (sebelum) vs test (sesudah). Gate OOS-positif
kalau delta net >= 0 dan PF tak turun di KEDUA half."""
import csv, sys, re, statistics as st
from datetime import datetime, timezone, timedelta

WIB = timezone(timedelta(hours=7))
sys.path.insert(0, "tools")
from journal_sidecar import load_corrections, usd_real

corr = load_corrections("logs/regime_journal_corrections.csv")
rows = list(csv.DictReader(open("logs/regime_journal.csv", encoding="utf-8-sig", errors="ignore")))

def num(v):
    m = re.findall(r"-?\d+\.?\d*", str(v or "").replace(",", ""))
    return float(m[0]) if m else None

obs = []
for r in rows:
    if (r.get("event_kind") or "") != "SELL" or (r.get("regime") or "") != "D_MIGRATED":
        continue
    ts = int(float(r["ts"]))
    tok = (r.get("token") or "")[:16].lower()
    u = num(r.get("usd")); u2 = usd_real(corr, r.get("ts"), tok, u or 0.0)
    vr = num(r.get("vol_ratio"))  # entry_ctx: vol ratio SAAT ENTRY
    if not u2 or vr is None:
        continue
    obs.append(dict(ts=ts, tok=tok, usd=u2, vr=vr))

cut = st.median([o["ts"] for o in obs])
d = datetime.fromtimestamp(cut, tz=WIB)
print(f"n={len(obs)} D-closes dgn entry_ctx vol_ratio | split median-ts = {d:%d/%m %Y %H:%M} WIB")

def half(o, lo, hi):
    return [x for x in obs if lo <= x["ts"] < hi]

def run(sl, T):
    sel = [x for x in sl if x["vr"] >= T] if T is not None else sl
    pnl = [x["usd"] for x in sel]
    wins = [x for x in pnl if x > 0]; losses = [x for x in pnl if x < 0]
    wr = len(wins)/len(pnl)*100 if pnl else 0
    pf = (sum(wins)/abs(sum(losses))) if losses and wins else float("inf")
    pf1 = pf
    if wins:
        w2 = sorted(wins)[:-1]  # ex-top-1: buang winner TERBESAR
        pf1 = (sum(w2)/abs(sum(losses))) if losses and w2 else float("inf")
    pfs = f"{pf:.2f}" if (losses and wins) else ("inf" if wins else "0")
    pfs1 = f"{pf1:.2f}" if (losses and w2) else ("inf" if wins else "0")
    return dict(n=len(sel), wr=wr, pf=pfs, pf1=pfs1, net=sum(pnl))

print(f"\n{'half':10s} {'gate':10s} {'n':>4s} {'WR%':>6s} {'PF':>6s} {'PF*':>6s} {'net$':>10s}")
A = half(None, 0, cut); B = half(None, cut, 10**12)
res = {}
for name, sl in (("TRAIN", A), ("TEST ", B)):
    d0 = datetime.fromtimestamp(sl[0]["ts"], tz=WIB); d1 = datetime.fromtimestamp(sl[-1]["ts"], tz=WIB)
    for T in (None, 0.5, 0.8, 1.0, 1.2):
        r = run(sl, T)
        res[(name, T)] = r
        tlabel = "all" if T is None else f"vr>={T}"
        print(f"{name} {d0:%d/%m}-{d1:%d/%m} {tlabel:10s} {r['n']:4d} {r['wr']:6.1f} {r['pf']:>6s} {r['pf1']:>6s} {r['net']:>+10,.0f}")

print("\nVonis OOS (T=1.0): delta net & PF per half vs ungated")
for name in ("TRAIN", "TEST "):
    a, b = res[(name, None)], res[(name, 1.0)]
    dnet = b["net"] - a["net"]
    print(f"  {name}: net {a['net']:+,.0f} -> {b['net']:+,.0f} (delta {dnet:+,.0f}), n {a['n']}->{b['n']} (buang {a['n']-b['n']}), PF {a['pf']}->{b['pf']}")

# distribusi vr vs outcome (diagnostik monotonic)
print("\nDistribusi vr bucket (all-time D):")
for lo, hi in ((0, 0.5), (0.5, 1.0), (1.0, 1.5), (1.5, 99)):
    b = [o for o in obs if lo <= o["vr"] < hi]
    if b:
        w = sum(1 for o in b if o["usd"] > 0)
        pf = (sum(o["usd"] for o in b if o["usd"] > 0)/abs(sum(o["usd"] for o in b if o["usd"] < 0))) if any(o["usd"] < 0 for o in b) else float("inf")
        print(f"  vr {lo:.1f}-{hi if hi < 99 else '∞'}: n={len(b):3d} WR={w/len(b)*100:.0f}% net={sum(o['usd'] for o in b):>+8,.0f} PF={pf:.2f}")
