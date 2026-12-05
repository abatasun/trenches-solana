import csv, re, json, statistics as st, glob, os
P = "D:/bots/trenches-playbook-bot/logs/regime_journal.csv"
rows = [r for r in csv.DictReader(open(P, encoding="utf-8-sig")) if r.get("ts")]
def f(x):
    try: return float(x)
    except: return 0.0
def tsg(r): return int(float(r["ts"]))
sells = sorted([r for r in rows if r["event_kind"] == "SELL"], key=tsg)
buys = sorted([r for r in rows if r["event_kind"] == "BUY"], key=tsg)
now = tsg(sells[-1])
ss7 = [s for s in sells if tsg(s) >= now - 604800]
bs7 = [b for b in buys if tsg(b) >= now - 604800]
print("== 7d BUY per regime: n, notional (entry_usd) ==")
regs = {}
for b in bs7: regs.setdefault(b["regime"], []).append(b)
for rg, bb in sorted(regs.items(), key=lambda kv: -sum(f(x['entry_usd']) for x in kv[1])):
    note = [f(x["entry_usd"]) for x in bb]
    print(f"{rg[:12]:12s} n_buy={len(bb):3d} notional med={st.median(note):8.1f} max={max(note):9.1f} sum={sum(note):9.1f}")
print("== 7d SELL losers: MFE & peak/entry ==")
pem = {}
for b in buys: pem.setdefault(b["token"], []).append(b)
for s in ss7:
    cand = [b for b in pem.get(s["token"], []) if tsg(b) <= tsg(s)]
    b = cand[-1] if cand else None
    if f(s["usd"]) < 0:
        m = re.search(r'peak \$([0-9.eE+-]+)', s["msg"])
        pe = (f(m.group(1)) / f(b["price"])) if (m and b and f(b["price"])) else 0
        print(f"{s['symbol'][:9]:9s} {s['regime'][:10]:10s} out={f(s['outcome_pct']):6.1f}% mfe={s['mfe_pct']:>7s} bars_mfe={s['bars_to_mfe']:>4s} peak/entry={pe:.3f} hold={((tsg(s)-tsg(b))/60 if b else -1):7.1f}m entry_usd={f(b['entry_usd']) if b else f(s['entry_usd']):8.1f}")
print("== state open positions ==")
for p in glob.glob("D:/bots/trenches-playbook-bot/state/*.json"):
    try:
        d = json.load(open(p, encoding="utf-8"))
    except Exception:
        continue
    pos = d.get("positions") or (d.get("state", {}) or {}).get("positions")
    if pos:
        print(p, json.dumps(pos)[:600])
print("== sizing config grep ==")
os.system('grep -rn "D_MIGRATED" D:/bots/trenches-playbook-bot/config*.json D:/bots/trenches-playbook-bot/*.yaml D:/bots/trenches-playbook-bot/*.yml 2>/dev/null | head -5')
os.system('grep -rln "position_usd\\|size_usd\\|notional" D:/bots/trenches-playbook-bot --include=*.py | head -5')
