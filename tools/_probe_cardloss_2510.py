import csv, re, statistics as st
P = "D:/bots/trenches-playbook-bot/logs/regime_journal.csv"
rows = [r for r in csv.DictReader(open(P, encoding="utf-8-sig")) if r.get("ts")]
def f(x):
    try: return float(x)
    except: return 0.0
def tsg(r): return int(float(r["ts"]))
sells = sorted([r for r in rows if r["event_kind"] == "SELL"], key=tsg)
buys = sorted([r for r in rows if r["event_kind"] == "BUY"], key=tsg)
now = tsg(sells[-1])
print(f"total SELL={len(sells)} BUY={len(buys)} now={now}")
bi = 0; pairs = {}
for s in sells:
    tk = s["token"]
    cand = [b for b in buys if b["token"] == tk and tsg(b) <= tsg(s)]
    pairs[id(s)] = cand[-1] if cand else None
def close_stats(ss):
    pnl = [f(s["usd"]) for s in ss]
    wins = [x for x in pnl if x > 0]; losses = [x for x in pnl if x < 0]
    wr = len(wins) / len(pnl) * 100 if pnl else 0
    pf = sum(wins) / abs(sum(losses)) if losses and sum(losses) != 0 else float('inf') if wins else 0
    fee = 0.0
    for s in ss:
        b = pairs[id(s)]
        notional = f(s["entry_usd"]) or (f(b["usd"]) if b else 0)
        fee += notional * (f(s["entry_cost_pct"]) + f(s["exit_cost_pct"])) / 100
    g = sum(pnl)
    return dict(n=len(pnl), wr=wr, pf=pf, gross=g, fee=fee, net=g - fee,
                aw=(sum(wins) if wins else 0) / len(wins) if wins else 0,
                al=(sum(losses) / len(losses)) if losses else 0)
print("== last15 (by close ts) vs kartu ==")
last15 = sells[-15:]
for s in last15:
    b = pairs[id(s)]
    hold = (tsg(s) - tsg(b)) / 60 if b else -1
    m = re.search(r'peak \$([0-9.eE+-]+)', s["msg"])
    pk = m.group(1) if m else "-"
    print(f"{s['symbol'][:9]:9s} {s['regime'][:10]:10s} out={f(s['outcome_pct']):7.1f}% usd={f(s['usd']):8.1f} hold={hold:6.1f}m xc={s['exit_reason'][:28]:28s} pk={pk:9s}")
print("last15:", close_stats(last15))
for lbl, sec in [("24h", 86400), ("72h", 259200), ("7d", 604800)]:
    ss = [s for s in sells if tsg(s) >= now - sec]
    print(lbl, close_stats(ss))
print("== 7d per regime ==")
ss7 = [s for s in sells if tsg(s) >= now - 604800]
regs = {}
for s in ss7: regs.setdefault(s["regime"], []).append(s)
for rg, ss in sorted(regs.items(), key=lambda kv: -len(kv[1])):
    c = close_stats(ss)
    print(f"{rg[:12]:12s} n={c['n']:3d} WR={c['wr']:5.1f}% PF={c['pf']:5.2f} gross={c['gross']:9.1f} fee={c['fee']:7.1f} net={c['net']:9.1f} avgW={c['aw']:6.1f} avgL={c['al']:6.1f}")
print("== 7d trailing(K85) outcome dist ==")
outs = sorted(f(s["outcome_pct"]) for s in ss7 if "K85" in s["exit_reason"] or "trailing" in s["exit_reason"].lower())
if outs: print(f"n={len(outs)} min={outs[0]:.1f}% med={st.median(outs):.1f}% max={outs[-1]:.1f}%")
print("== 7d churn per token (n_sell>=3) ==")
ch = {}
for s in ss7: ch.setdefault(s["token"], []).append(s)
for tk, ss in sorted(ch.items(), key=lambda kv: -sum(f(x['usd']) for x in kv[1])):
    if len(ss) >= 3:
        print(f"{tk[:10]} n={len(ss)} sum={sum(f(x['usd']) for x in ss):8.1f} out={[round(f(x['outcome_pct']),1) for x in ss]}")
print("== instant exits 7d (hold<5m) ==")
for s in ss7:
    b = pairs[id(s)]
    if b and (tsg(s) - tsg(b)) < 300:
        eb = f(b["price"])
        m = re.search(r'peak \$([0-9.eE+-]+)', s["msg"])
        pk = float(m.group(1)) if m else 0
        print(f"{s['symbol'][:9]} hold={(tsg(s)-tsg(b))/60:.1f}m entry_px={f(b['price']):.3e} exit_px={f(s['price']):.3e} eb={eb:.3e} chg={(f(s['price'])/eb-1)*100 if eb else 0:6.1f}% out={f(s['outcome_pct']):.1f}% peak={pk:.3e} peak/entry={pk / eb if eb else 0:.3f} ctx={s['entry_ctx_json'][:80]}")
print("== 7d top losers/winners ==")
srt = sorted(ss7, key=lambda s: f(s["usd"]))
for s in srt[:5]: print(f"LOSS {s['symbol'][:9]} {f(s['usd']):8.1f} {f(s['outcome_pct']):6.1f}% {s['exit_reason'][:24]}")
for s in srt[-3:]: print(f"WIN  {s['symbol'][:9]} {f(s['usd']):8.1f} {f(s['outcome_pct']):6.1f}% {s['exit_reason'][:24]}")
print("== ec 7d ==")
ecs = [f(s["entry_cost_pct"]) for s in ss7 if s["entry_cost_pct"]]
if ecs: print(f"n={len(ecs)} med={st.median(ecs):.2f}% mean={st.mean(ecs):.2f}%")
