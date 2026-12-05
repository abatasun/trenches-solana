# -*- coding: utf-8 -*-
"""_probe_lot_0411.py — pecahan lot & exit_reason 7d + detail 2 close besar (read-only)."""
import csv, sys, re
from datetime import datetime, timezone, timedelta
sys.path.insert(0, "tools")
from journal_sidecar import load_corrections, usd_real

WIB = timezone(timedelta(hours=7))
corr = load_corrections("logs/regime_journal_corrections.csv")
J = "logs/regime_journal.csv"
rows = list(csv.DictReader(open(J, encoding="utf-8-sig", errors="ignore")))
now = max(int(float(r["ts"])) for r in rows if r.get("ts"))
W7 = now - 7*86400

def num(v):
    m = re.findall(r"-?\d+\.?\d*", str(v or "").replace(",", ""))
    return float(m[0]) if m else None

sells7 = []
for r in rows:
    if (r.get("event_kind") or "") != "SELL":
        continue
    ts = int(float(r["ts"]))
    if ts < W7:
        continue
    tok = (r.get("token") or "")[:16].lower()
    u = num(r.get("usd")); u2 = usd_real(corr, r.get("ts"), tok, u or 0.0)
    pct = num(r.get("outcome_pct"))
    lot = (abs(u2)/abs(pct)*100) if (u2 and pct) else None
    sells7.append(dict(ts=ts, tok=tok, sym=r.get("symbol"), reg=r.get("regime"),
                       usd=u2, pct=pct, lot=lot,
                       rsn=(r.get("exit_reason") or "")[:24],
                       mfe=num(r.get("mfe_pct")), b2m=num(r.get("bars_to_mfe"))))

print("=== 7d pecahan lot ===")
bylot = {}
for s in sells7:
    k = int(round((s["lot"] or 0)/1000))*1000 if s["lot"] else 0
    key = f"${k:,}" if k else "?"
    bylot.setdefault(key, []).append(s)
for k in sorted(bylot, key=lambda x: -abs(sum(s["usd"] for s in bylot[x]))):
    v = bylot[k]
    w = [s["usd"] for s in v if s["usd"] > 0]; l = [s["usd"] for s in v if s["usd"] < 0]
    pf = (sum(w)/abs(sum(l))) if l and w else float("inf") if w else 0.0
    print(f"  lot {k:>7}: n={len(v):2d} net={sum(s['usd'] for s in v):>+10,.2f} WR={len(w)/len(v)*100:.0f}% PF={pf:.2f}")

print("\n=== 7d per exit_reason ===")
byr = {}
for s in sells7:
    byr.setdefault(s["rsn"] or "?", []).append(s)
for k in sorted(byr, key=lambda x: -abs(sum(s["usd"] for s in byr[x]))):
    v = byr[k]
    print(f"  {k:24s} n={len(v):2d} net={sum(s['usd'] for s in v):>+10,.2f}")

print("\n=== semua close $10K-lot 7d (mfe=baris jurnal) ===")
for s in sorted(sells7, key=lambda x: x["ts"]):
    if s["lot"] and s["lot"] > 5000:
        d = datetime.fromtimestamp(s["ts"], tz=WIB)
        print(f"  {d:%d/%m %H:%M} {s['sym'][:12]:12s} {s['reg'][:11]:11s} {s['usd']:>+9,.2f} pct={s['pct']:+.2f} mfe={s['mfe']} b2m={s['b2m']} rsn={s['rsn']}")

print("\n=== 2 close besar: entry vs exit (exit_diag) ===")
import csv as _c
diag = list(_c.DictReader(open("logs/regime_exit_diag.csv", encoding="utf-8-sig", errors="ignore")))
for tok16 in ("0xe934e36a439c94", "0xb0007d59fe4050"):
    e = [d for d in diag if d.get("token", "").startswith(tok16[:14])]
    for d in e:
        print(f"  {d.get('ts_local') or d.get(list(d.keys())[0])} {d.get('kind','?'):5s} px={d.get('ev_price') or d.get('entry_px')} "
              f"src={d.get('ev_src') or d.get('entry_src','')} note={(d.get('verdict') or d.get('note') or '')[:60]}")
