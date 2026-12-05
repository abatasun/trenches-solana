# -*- coding: utf-8 -*-
"""_probe_perf_15_10.py — audit kinerja regime (read-only)."""
import csv, sys, io, statistics as st
from datetime import datetime, timezone, timedelta
sys.path.insert(0, "tools")
from journal_sidecar import load_corrections, usd_real, is_corrected

J = "logs/regime_journal.csv"
corr = load_corrections("logs/regime_journal_corrections.csv")
print(f"sidecar rows={len(corr)} sigma_nonzero={sum(v for v in corr.values() if v)}")

rows = []
with open(J, encoding="utf-8-sig", newline="") as f:
    for r in csv.DictReader(f):
        rows.append(r)
print(f"total rows={len(rows)}")

now = max(int(float(r["ts"])) for r in rows if r.get("ts"))
W7 = now - 7*86400; H24 = now - 86400

def parse_usd(v):
    import re
    m = re.findall(r"-?\d+\.?\d*", str(v).replace(",", ""))
    return float(m[0]) if m else None

# --- collect SELLs (kind column = event_kind) ---
sells = []
buys_by_tok = {}
for r in rows:
    k = (r.get("event_kind") or "").strip()
    ts = int(float(r["ts"])) if r.get("ts") else None
    tok = (r.get("token") or "")[:16].lower()
    sym = r.get("symbol") or ""
    reg = r.get("regime") or ""
    if k == "BUY":
        u = parse_usd(r.get("usd"))
        buys_by_tok.setdefault(tok, []).append((ts, u, sym, reg))
    elif k == "SELL":
        u = parse_usd(r.get("usd"))
        u2 = usd_real(corr, ts, tok, u if u is not None else 0.0)
        pct = parse_usd(r.get("outcome_pct"))
        reason = (r.get("exit_reason") or "")[:28]
        ec = parse_usd(r.get("entry_cost_pct")); xc = parse_usd(r.get("exit_cost_pct"))
        sells.append(dict(ts=ts, tok=tok, sym=sym, reg=reg, usd=u, real=u2,
                          pct=pct, reason=reason, ec=ec, xc=xc,
                          corr=is_corrected(corr, ts, tok)))

def agg(sl, label):
    if not sl:
        print(f"{label}: n=0"); return
    pnl = [s["real"] for s in sl]
    wins = [x for x in pnl if x > 0]; losses = [x for x in pnl if x < 0]
    wr = len(wins)/len(pnl)*100 if pnl else 0
    pf = (sum(wins)/abs(sum(losses))) if losses else float("inf")
    net = sum(pnl)
    # net after costs (ec+xc % of notional 1000 default)
    netc = 0.0
    for s in sl:
        ec = s["ec"] if s["ec"] is not None else 1.75
        xc = s["xc"] if s["xc"] is not None else 1.75
        notional = 1000.0
        netc += s["real"] - notional*(ec+xc)/100.0
    aw = f"{st.mean(wins):,.2f}" if wins else "0"
    al = f"{st.mean(losses):,.2f}" if losses else "0"
    pfs = f"{pf:.2f}" if losses else "inf"
    print(f"{label}: n={len(sl)} WR={wr:.1f}% PF={pfs} net=${net:,.2f} net-cost=${netc:,.2f} avgW=${aw} avgL=${al}")

def cohort(sl, lo, hi, label):
    agg([s for s in sl if lo <= s["ts"] < hi], label)

print("\n=== ALL-TIME (usd_real, sidecar-aware) ===")
agg(sells, "all")
# per regime all-time
from collections import defaultdict
byreg = defaultdict(list)
for s in sells: byreg[s["reg"]].append(s)
for reg in sorted(byreg, key=lambda k: -len(byreg[k])):
    agg(byreg[reg], f"  {reg}")

print("\n=== 7 HARI ===")
cohort(sells, W7, now+1, "7d")
byreg7 = defaultdict(list)
for s in sells:
    if s["ts"] >= W7: byreg7[s["reg"]].append(s)
for reg in sorted(byreg7, key=lambda k: -len(byreg7[k])):
    agg(byreg7[reg], f"  {reg}")

print("\n=== 24 JAM ===")
cohort(sells, H24, now+1, "24h")

print("\n=== PF ex-top-k (7d) ===")
p7 = sorted([s for s in sells if s["ts"] >= W7], key=lambda s: -s["real"])
wins = [s["real"] for s in p7 if s["real"] > 0]; losses = [s["real"] for s in p7 if s["real"] < 0]
for k in range(0, 6):
    w = wins[k:]
    pf = (sum(w)/abs(sum(losses))) if losses and w else float("inf") if w else 0
    print(f"  ex-top-{k}: PF={pf:.2f}")

print("\n=== MDD ekuitas 7d (modal 1000/posisi, kronologis) ===")
eq = 0.0; peak = 0.0; mdd = 0.0
for s in sorted([x for x in sells if x["ts"] >= W7], key=lambda x: x["ts"]):
    eq += s["real"]
    peak = max(peak, eq); mdd = min(mdd, eq - peak)
print(f"  net kumulatif={eq:,.2f} peak={peak:,.2f} MDD={mdd:,.2f}")

print("\n=== 12 close terakhir (usd_real) ===")
for s in sorted(sells, key=lambda x: -x["ts"])[:12]:
    d = datetime.fromtimestamp(s["ts"], tz=timezone(timedelta(hours=7)))
    print(f"  {d:%d/%H:%M} {s['sym'][:12]:12s} {s['reg'][:12]:12s} {s['real']:>+9.2f} pct={s['pct']} rsn={s['reason']}{' CORR' if s['corr'] else ''}")

print("\n=== PACE 7d: entry vs close ===")
n_buy7 = sum(1 for r in rows if (r.get("event_kind") or "")=="BUY" and r.get("ts") and int(float(r["ts"]))>=W7)
n_sell7 = len([s for s in sells if s["ts"]>=W7])
print(f"  masuk {n_buy7} / tutup {n_sell7}")
skips = [r for r in rows if (r.get("event_kind") or "")=="NOTE" and "SKIP" in (r.get("msg") or "") and r.get("ts") and int(float(r["ts"]))>=W7]
print(f"  SKIP notes 7d={len(skips)}")

print("\n=== open positions (BUY tanpa SELL berikutnya) ===")
last_evt = {}
for r in rows:
    k=(r.get("event_kind") or "").strip()
    if k in ("BUY","SELL","DCA-FILL") and r.get("ts"):
        tok=(r.get("token") or "")[:16].lower()
        last_evt[tok]=(k, int(float(r["ts"])), r.get("symbol") or "", r.get("regime") or "")
open_pos=[(t,v) for t,v in last_evt.items() if v[0] in ("BUY","DCA-FILL")]
print(f"  n_open~={len(open_pos)}")
