# -*- coding: utf-8 -*-
"""_probe_dvr2_0411.py — OOS split-waktu gate kedua D: HINDARI vr 1.5-3.0.
Hipotesis dari studi bucket (_probe_vrstudy_0411.py): zona menengah beracun di D.
Kombinasi diuji: K136 saja (vr>=0.8) vs K136 + bans vr 1.5-3.0.
OOS-positif = delta net >=0 & PF tak turun di KEDUA half (median-ts split)."""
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
    tok = (r.get("token") or "")[:16].lower()
    u = num(r.get("usd")); u2 = usd_real(corr, r.get("ts"), tok, u or 0.0)
    vr = num(r.get("vol_ratio"))
    if not u2 or vr is None:
        continue
    obs.append(dict(ts=int(float(r["ts"])), usd=u2, vr=vr))

cut = st.median([o["ts"] for o in obs])
print(f"n={len(obs)} | split median-ts = {datetime.fromtimestamp(cut, tz=WIB):%d/%m/%Y %H:%M} WIB")

def run(sl, mode):
    if mode == "all":
        sel = sl
    elif mode == "k136":          # vr>=0.8 atau None (None=gagal pasca-K99? post-K99 semua ada vr di entry_ctx -> None sudah jarang; di data ini None sudah difilter)
        sel = [o for o in sl if o["vr"] >= 0.8]
    elif mode == "k136+band":     # + buang 1.5-3.0
        sel = [o for o in sl if o["vr"] >= 0.8 and not (1.5 <= o["vr"] < 3.0)]
    pnl = [o["usd"] for o in sel]
    wins = [x for x in pnl if x > 0]; losses = [x for x in pnl if x < 0]
    wr = len(wins)/len(pnl)*100 if pnl else 0
    pf = (sum(wins)/abs(sum(losses))) if losses and wins else (float("inf") if wins else 0.0)
    pw = sorted(wins)[:-1] if wins else []
    pf1 = (sum(pw)/abs(sum(losses))) if losses and pw else (float("inf") if pw else 0.0)
    return dict(n=len(sel), wr=wr, net=sum(pnl), pf=pf, pf1=pf1)

res = {}
for name, sl in (("TRAIN", [o for o in obs if o["ts"] < cut]), ("TEST", [o for o in obs if o["ts"] >= cut])):
    d0 = datetime.fromtimestamp(sl[0]["ts"], tz=WIB); d1 = datetime.fromtimestamp(sl[-1]["ts"], tz=WIB)
    for mode in ("all", "k136", "k136+band"):
        r = run(sl, mode)
        res[(name, mode)] = r
        print(f"{name} {d0:%d/%m}-{d1:%d/%m} {mode:10s} n={r['n']:3d} WR={r['wr']:5.1f}% PF={r['pf']:5.2f} PF*={r['pf1']:5.2f} net={r['net']:>+10,.0f}")

print("\nDelta TEST vs TRAIN (mode - all):")
for mode in ("k136", "k136+band"):
    dT = res[("TRAIN", mode)]["net"] - res[("TRAIN", "all")]["net"]
    dE = res[("TEST", mode)]["net"] - res[("TEST", "all")]["net"]
    print(f"  {mode:10s} TRAIN {dT:>+9,.0f} | TEST {dE:>+9,.0f}")
