# -*- coding: utf-8 -*-
import csv, sys, statistics as st
from collections import defaultdict
sys.path.insert(0, "tools")
from journal_sidecar import load_corrections, usd_real
corr = load_corrections("logs/regime_journal_corrections.csv")
rows = list(csv.DictReader(open("logs/regime_journal.csv", encoding="utf-8-sig", newline="")))
now = max(int(float(r["ts"])) for r in rows)
W7 = now - 7*86400
def pf(x): 
    import re
    m = re.findall(r"-?\d+\.?\d*", str(x).replace(",", "")); return float(m[0]) if m else None
# BUY ts per token (BUY terakhir sebelum SELL)
sells7 = [r for r in rows if (r.get("event_kind") or "").strip()=="SELL" and int(float(r["ts"]))>=W7]
# kohort entry-based: SELL dgn BUY ts >= W7
buy_ts = {}
for r in rows:
    if (r.get("event_kind") or "").strip()=="BUY":
        t=(r["token"] or "")[:16].lower()
        ts=int(float(r["ts"]))
        if t not in buy_ts or ts>buy_ts[t]: buy_ts[t]=ts
coh = [r for r in sells7 if buy_ts.get((r["token"] or "")[:16].lower(), 0) >= W7]
def rep(sl, label):
    pnl=[usd_real(corr, int(float(r["ts"])), (r["token"] or "")[:16].lower(), pf(r.get("usd")) or 0.0) for r in sl]
    w=[x for x in pnl if x>0]; l=[x for x in pnl if x<0]
    PFv = sum(w)/abs(sum(l)) if l and w else None
    ec=[pf(r.get("entry_cost_pct")) for r in sl if pf(r.get("entry_cost_pct")) is not None]
    xc=[pf(r.get("exit_cost_pct")) for r in sl if pf(r.get("exit_cost_pct")) is not None]
    print(f"{label}: n={len(sl)} WR={len(w)/len(pnl)*100:.1f}% PF={PFv:.2f}" if PFv else f"{label}: n={len(sl)} PF=inf/na", 
          f"net=${sum(pnl):,.2f} medEC={st.median(ec) if ec else None} medXC={st.median(xc) if xc else None}")
rep(coh, "7d ENTRY-based (BUY>=W7)")
rep(sells7, "7d CLOSE-based")
# distribusi exit_reason 7d
d = defaultdict(lambda:[0,0.0])
for r in sells7:
    rr=(r.get("exit_reason") or "?")[:24]
    u=usd_real(corr, int(float(r["ts"])), (r["token"] or "")[:16].lower(), pf(r.get("usd")) or 0.0)
    d[rr][0]+=1; d[rr][1]+=u
for k,v in sorted(d.items(), key=lambda x:-x[1][0]):
    print(f"  {k:26s} n={v[0]:3d} Σ=${v[1]:,.2f}")
