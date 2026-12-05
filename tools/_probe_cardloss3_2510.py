import csv, subprocess
P = "D:/bots/trenches-playbook-bot/logs/regime_journal.csv"
rows = [r for r in csv.DictReader(open(P, encoding="utf-8-sig")) if r.get("ts")]
def f(x):
    try: return float(x)
    except: return 0.0
buys = [r for r in rows if r["event_kind"] == "BUY" and r["regime"] in ("D_MIGRATED", "C_POSTPUMP")]
buys.sort(key=lambda r: float(r["ts"]))
print("== last 12 BUY notional (usd col / entry_usd) per regime ==")
for b in buys[-12:]:
    import datetime
    t = datetime.datetime.fromtimestamp(float(b["ts"])).strftime("%d/%m %H:%M")
    print(f"{t} {b['regime'][:10]:10s} usd={b['usd']:>9s} entry_usd={b['entry_usd']:>9s} {b['symbol'][:8]}")
r = subprocess.run(["grep", "-rn", "-i", "D_MIGRATED", "D:/bots/trenches-playbook-bot/src/regime/money.py"], capture_output=True, text=True)
print("== money.py D_MIGRATED ==")
print(r.stdout[:800])
r2 = subprocess.run(["grep", "-rln", "-i", "size_usd\\|notional\\|position_size", "D:/bots/trenches-playbook-bot/src/regime/"], capture_output=True, text=True)
print("== files ==")
print(r2.stdout)
