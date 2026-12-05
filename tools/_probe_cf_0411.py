# -*- coding: utf-8 -*-
"""_probe_cf_0411.py — counterfactual kasar 7d (ESTIMASI aritmetika jurnal, BUKAN replay):
(A) TRAIL_LIVE dgn trail 6% alih2 10%: exit%_baru = peak% - 6, peak% ~= exit% + 10 (fill=level tervalidasi 2 close besar, dev <0,2%).
(B) TP fill di LEVEL (+5% dari entry) alih2 harga observasi: usd_baru = +5% x lot.
Path-dependence diabaikan (pitfall 2.107) -> label ESTIMASI."""
import csv, sys, re
sys.path.insert(0, "tools")
from journal_sidecar import load_corrections, usd_real

corr = load_corrections("logs/regime_journal_corrections.csv")
rows = list(csv.DictReader(open("logs/regime_journal.csv", encoding="utf-8-sig", errors="ignore")))
now = max(int(float(r["ts"])) for r in rows if r.get("ts"))
W7 = now - 7*86400

def num(v):
    m = re.findall(r"-?\d+\.?\d*", str(v or "").replace(",", ""))
    return float(m[0]) if m else None

net_real = netA = netB = 0.0
nA = nB = 0
det = []
for r in rows:
    if (r.get("event_kind") or "") != "SELL":
        continue
    ts = int(float(r["ts"]))
    if ts < W7:
        continue
    tok = (r.get("token") or "")[:16].lower()
    u = num(r.get("usd")); u2 = usd_real(corr, r.get("ts"), tok, u or 0.0)
    pct = num(r.get("outcome_pct"))
    if not u2 or pct is None:
        continue
    lot = abs(u2)/abs(pct)*100
    rsn = (r.get("exit_reason") or "")[:16]
    net_real += u2
    if rsn.startswith("TRAIL_LIVE") and pct < 0:
        peak = pct + 10.0
        new_pct = max(peak - 6.0, pct)  # trail lebih sempit tak pernah lebih buruk
        uA = u2/abs(pct)*100*abs(new_pct)/100 if False else lot*new_pct/100
        netA += uA; nA += 1
        det.append(f"  A {tok[:10]} pct={pct:+.2f} -> {new_pct:+.2f} (lot ${lot:,.0f}) {u2:>+9,.2f} -> {uA:>+9,.2f}")
    elif rsn.startswith("TP") and pct < 0:
        uB = lot*5.0/100  # fill di level TP +5%
        netB += uB; nB += 1
        det.append(f"  B {tok[:10]} pct={pct:+.2f} -> +5.00 (lot ${lot:,.0f}) {u2:>+9,.2f} -> {uB:>+9,.2f}")
    else:
        netA += u2; netB += u2

print(f"7d real        : net={net_real:>+10,.2f}")
print(f"(A) trail 6%   : net={netA:>+10,.2f}  (delta {netA-net_real:>+10,.2f} pada {nA} close TRAIL_LIVE negatif)")
print(f"(B) TP @ level : net={netB:>+10,.2f}  (delta {netB-net_real:>+10,.2f} pada {nB} close TP negatif)")
print("\n".join(det))
