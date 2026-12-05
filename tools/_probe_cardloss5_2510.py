import csv, json, subprocess, datetime
r = subprocess.run(["git", "-C", "D:/bots/trenches-playbook-bot", "log", "--oneline", "--since=2026-10-22", "--date=format:%d/%m %H:%M", "--pretty=%ad %h %s"], capture_output=True, text=True)
print("== git log 22-25/10 ==")
print(r.stdout[:1500])
P = "D:/bots/trenches-playbook-bot/logs/regime_journal.csv"
rows = [r2 for r2 in csv.DictReader(open(P, encoding="utf-8-sig")) if r2.get("ts")]
def f(x):
    try: return float(x)
    except: return 0.0
buys = sorted([x for x in rows if x["event_kind"] == "BUY"], key=lambda x: float(x["ts"]))
sells = sorted([x for x in rows if x["event_kind"] == "SELL"], key=lambda x: float(x["ts"]))
# K104 deploy ts: cari BUY pertama yang usd col-nya bukan 1000 pada lane D_MIGRATED setelah 22/10
k104_ts = None
for b in buys:
    if b["regime"] == "D_MIGRATED" and float(b["ts"]) > 1792323600 and b["usd"] and f(b["usd"]) < 1000:
        k104_ts = float(b["ts"]); break
print("k104_ts(first D tiered entry)=", k104_ts, datetime.datetime.fromtimestamp(k104_ts) if k104_ts else "")
pem = {}
for b in buys: pem.setdefault(b["token"], []).append(b)
def kohort(cutoff, label):
    cs = []
    for s in sells:
        cand = [b for b in pem.get(s["token"], []) if float(b["ts"]) >= cutoff]
        if cand: cs.append(s)
    pnl = [f(s["usd"]) for s in cs]
    wins = [x for x in pnl if x > 0]; losses = [x for x in pnl if x < 0]
    wr = len(wins)/len(pnl)*100 if pnl else 0
    pf = sum(wins)/abs(sum(losses)) if losses else float('inf')
    print(f"{label}: n={len(pnl)} WR={wr:.0f}% PF={pf:.2f} gross={sum(pnl):+.1f} win_sum={sum(wins):+.1f} loss_sum={sum(losses):+.1f}")
    for s in cs:
        b = sorted(cand, key=lambda x: float(x["ts"]))[-1] if (cand := [x for x in pem.get(s["token"], []) if float(x["ts"]) >= cutoff]) else None
        print(f"   {s['symbol'][:9]:9s} in_usd={f(b['usd']) if b else 0:8.1f} out={f(s['outcome_pct']):6.1f}% pnl={f(s['usd']):+8.1f}")
kohort(1792350000, "KOHORT pasca-K104(entry>=23/10 15:00)")
