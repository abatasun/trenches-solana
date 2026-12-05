# -*- coding: utf-8 -*-
import csv, sys, re
from collections import defaultdict
sys.path.insert(0, "tools")
from journal_sidecar import load_corrections, usd_real
corr = load_corrections("logs/regime_journal_corrections.csv")
rows = list(csv.DictReader(open("logs/regime_journal.csv", encoding="utf-8-sig", newline="")))
now = max(int(float(r["ts"])) for r in rows); W7 = now - 7*86400
def pf(x):
    m = re.findall(r"-?\d+\.?\d*", str(x).replace(",", "")); return float(m[0]) if m else None
d = defaultdict(lambda:[0,0.0])
for r in rows:
    if (r.get("event_kind") or "").strip()!="SELL" or int(float(r["ts"]))<W7: continue
    if (r.get("exit_reason") or "").strip(): continue
    msg=(r.get("msg") or "?")
    # normalisasi angka di msg biar kelompoknya stabil
    key=re.sub(r"\$[\d.e+-]+|\d+\.?\d*(j|jam|mnt|m|%)?", "X", msg)[:60]
    u=usd_real(corr, int(float(r["ts"])), (r["token"] or "")[:16].lower(), pf(r.get("usd")) or 0.0)
    d[key][0]+=1; d[key][1]+=u
for k,v in sorted(d.items(), key=lambda x:-x[1][0])[:8]:
    print(f"n={v[0]:3d} Σ=${v[1]:>9,.2f} | {k}")
