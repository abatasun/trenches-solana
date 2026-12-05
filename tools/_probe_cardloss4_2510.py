import csv, re, json
P = "D:/bots/trenches-playbook-bot/logs/regime_journal.csv"
rows = [r for r in csv.DictReader(open(P, encoding="utf-8-sig")) if r.get("ts")]
def f(x):
    try: return float(x)
    except: return 0.0
def tsg(r): return int(float(r["ts"]))
buys = sorted([r for r in rows if r["event_kind"] == "BUY"], key=tsg)
sells = sorted([r for r in rows if r["event_kind"] == "SELL"], key=tsg)
now = tsg(sells[-1])
print("== mcap entry: D_MIGRATED 7d + churn 0x985ff6 ==")
for b in buys:
    if tsg(b) < now - 604800: continue
    ctx = {}
    try: ctx = json.loads(b["entry_ctx_json"] or "{}")
    except Exception: pass
    mc = f(b["mcap_usd"]) or ctx.get("mcap_usd", 0)
    if b["regime"] == "D_MIGRATED" or b["token"] == "0x985ff6b0d43ea" or f(b["usd"]) in (10.0, 100.0, 1000.0):
        print(f"{b['regime'][:10]:10s} {b['symbol'][:9]:9s} usd={f(b['usd']):8.1f} mcap={mc:12.0f} retrace={ctx.get('retrace_pct','-')} volr={ctx.get('vol_ratio','-')}")
print("== TRAIL_LIVE 7d: trigger -10% dari peak vs realized ==")
pem = {}
for b in buys: pem.setdefault(b["token"], []).append(b)
gaps = []
for s in sells:
    if tsg(s) < now - 604800: continue
    cand = [b for b in pem.get(s["token"], []) if tsg(b) <= tsg(s)]
    b = cand[-1] if cand else None
    m = re.search(r'peak \$([0-9.eE+-]+)', s["msg"])
    if not (m and b and f(b["price"])): continue
    pe = f(m.group(1)) / f(b["price"])
    if pe <= 1.0: continue
    hope = (1 - 0.10) * pe - 1
    real = f(s["outcome_pct"]) / 100
    gaps.append((real - hope) * 100)
    print(f"{s['symbol'][:9]:9s} peak/entry={pe:.3f} hope={hope*100:6.1f}% real={real*100:6.1f}% gap={(real-hope)*100:+5.1f}pt")
if gaps:
    gaps.sort()
    import statistics as st
    print(f"n={len(gaps)} med_gap={st.median(gaps):+.1f}pt min={gaps[0]:+.1f} max={gaps[-1]:+.1f}")
