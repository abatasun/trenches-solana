# -*- coding: utf-8 -*-
"""_probe_vrstudy_0411.py — validasi klaim ChatGPT ttg vol ratio dgn data jurnal D.
Klaim yang diuji (dari share 6aead338):
  C1: <0.8x hindari entry              -> sudah jadi K136 (OOS-positif)
  C2: 1.5-2.0 pantau; 2-3 kandidat     -> bandingkan PF bucket halus
  C3: 3.0-5.0 momentum tinggi          -> PF harus tinggi
  C4: >5.0 waspada lonjakan sesaat     -> performa harus MENURUN di vr>5
  C5: vol tinggi saat harga turun = distribusi -> vr tinggi + pct negatif lebih parah
Data: D_MIGRATED entry_ctx (kondisi SAAT ENTRY, n=137) + outcome.
"""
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
    obs.append(dict(ts=int(float(r["ts"])), usd=u2, vr=vr, pct=num(r.get("outcome_pct")) or 0.0))

def bucket(lo, hi, label):
    b = [o for o in obs if lo <= o["vr"] < hi]
    if not b:
        print(f"  {label:12s} n=0"); return
    w = sum(1 for o in b if o["usd"] > 0)
    wins = sum(o["usd"] for o in b if o["usd"] > 0)
    loss = abs(sum(o["usd"] for o in b if o["usd"] < 0))
    pf = (wins/loss) if loss else float("inf")
    print(f"  {label:12s} n={len(b):3d} WR={w/len(b)*100:3.0f}% net={sum(o['usd'] for o in b):>+8,.0f} PF={pf:.2f} pct_med={st.median([o['pct'] for o in b]):+.1f}%")

print(f"=== C1/C2/C3/C4: bucket halus D (n={len(obs)}) ===")
for lo, hi, lbl in ((0, 0.5, "0-0.5"), (0.5, 0.8, "0.5-0.8"), (0.8, 1.5, "0.8-1.5"),
                    (1.5, 2.0, "1.5-2.0"), (2.0, 3.0, "2.0-3.0"), (3.0, 5.0, "3.0-5.0"),
                    (5.0, 1e9, ">5.0")):
    bucket(lo, hi, lbl)

print("\n=== C5: vr tinggi + arah harga (outcome) ===")
hi_vr = [o for o in obs if o["vr"] >= 1.5]
pos = [o for o in hi_vr if o["pct"] > 0]; neg = [o for o in hi_vr if o["pct"] < 0]
for lbl, b in (("vr>=1.5 & win", pos), ("vr>=1.5 & loss", neg)):
    if b:
        print(f"  {lbl:15s} n={len(b):3d} usd_med={st.median([o['usd'] for o in b]):+8.2f} pct_med={st.median([o['pct'] for o in b]):+.1f}%")

# vr extreme: berapa % close di vr>5 yang rugi besar (<-20%)?
x5 = [o for o in obs if o["vr"] >= 5]
if x5:
    rugi = sum(1 for o in x5 if o["pct"] <= -20)
    print(f"\n  C4 detail vr>5: n={len(x5)}, rugi<=-20%: {rugi} ({rugi/len(x5)*100:.0f}%)")
