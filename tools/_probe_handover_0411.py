# -*- coding: utf-8 -*-
"""_probe_handover_0411.py — dekomposisi SELL per (BUY-regime -> SELL-regime).
Label regime SELL ≠ regime entry: posisi dibawa exit-only saat regime pindah
(dijurnal dgn regime BARU). Audit per-lane WAJIB filter murni dulu."""
import csv, re, sys
sys.path.insert(0, "tools")
from journal_sidecar import load_corrections, usd_real
from collections import Counter, defaultdict

corr = load_corrections("logs/regime_journal_corrections.csv")
rows = list(csv.DictReader(open("logs/regime_journal.csv", encoding="utf-8-sig", errors="ignore")))
def num(v):
    m = re.findall(r"-?\d+\.?\d*", str(v or "").replace(",", ""))
    return float(m[0]) if m else None
reg_buy, handover, pure = {}, [], []
for r in rows:
    k = r.get("event_kind"); tok = (r.get("token") or "")[:16].lower()
    if k == "BUY":
        reg_buy[tok] = r.get("regime")
    elif k == "SELL":
        u2 = usd_real(corr, r.get("ts"), tok, num(r.get("usd")) or 0.0)
        if not u2:
            continue
        rec = dict(usd=u2, sell=r.get("regime"), buy=reg_buy.get(tok))
        (handover if (rec["buy"] and rec["buy"] != rec["sell"]) else pure).append(rec)
c = Counter((h["buy"], h["sell"]) for h in handover)
print("=== handover (BUY-reg != SELL-reg) ===")
for (b_, s_), n in c.most_common(10):
    net = sum(x["usd"] for x in handover if x["buy"] == b_ and x["sell"] == s_)
    print(f"  {b_} -> {s_}: n={n} net={net:+,.0f}")
print("=== murni (BUY-reg == SELL-reg) ===")
byreg = defaultdict(list)
for x in pure:
    byreg[x["sell"]].append(x["usd"])
for reg, lst in sorted(byreg.items(), key=lambda kv: -len(kv[1])):
    w = sum(1 for x in lst if x > 0)
    wins = sum(x for x in lst if x > 0); loss = abs(sum(x for x in lst if x < 0))
    pf = wins/loss if loss else float("inf")
    print(f"  {reg:12s} n={len(lst):3d} WR={w/len(lst)*100:3.0f}% net={sum(lst):>+9,.0f} PF={pf:.2f}")
print(f"TOTAL murni n={len(pure)} net={sum(x['usd'] for x in pure):+,.0f} | handover n={len(handover)} net={sum(x['usd'] for x in handover):+,.0f}")
