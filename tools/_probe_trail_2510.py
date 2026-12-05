import csv, re, statistics as st
P = "D:/bots/trenches-playbook-bot/logs/regime_journal.csv"
rows = [r for r in csv.DictReader(open(P, encoding="utf-8-sig")) if r.get("ts")]
def f(x):
    try: return float(x)
    except: return 0.0
def tsg(r): return int(float(r["ts"]))
buys = sorted([r for r in rows if r["event_kind"] == "BUY"], key=tsg)
sells = sorted([r for r in rows if r["event_kind"] == "SELL"], key=tsg)
pem = {}
for b in buys: pem.setdefault(b["token"], []).append(b)
def match(s):
    cand = [b for b in pem.get(s["token"], []) if tsg(b) <= tsg(s)]
    return cand[-1] if cand else None
def era(s): return "LIVE" if "TRAIL_LIVE" in s["exit_reason"] else "BAR4H"
recs = []
for s in sells:
    if not s["exit_reason"].startswith("TRAIL"): continue
    b = match(s)
    m = re.search(r'peak \$([0-9.eE+-]+)', s["msg"])
    if not (m and b and f(b["price"])): continue
    pe = f(m.group(1)) / f(b["price"])
    recs.append(dict(era=era(s), pe=pe, out=f(s["outcome_pct"]), usd=f(s["usd"]),
                     hold=(tsg(s)-tsg(b))/60, sym=s["symbol"][:9], tk=s["token"],
                     ein=f(b["entry_usd"]) or f(b["usd"])))
print(f"TRAIL rows total={len(recs)}  LIVE={sum(1 for r in recs if r['era']=='LIVE')}  BAR4H={sum(1 for r in recs if r['era']=='BAR4H')}")
for e in ("LIVE", "BAR4H"):
    rs = [r for r in recs if r["era"] == e]
    if not rs: continue
    pes = sorted(r["pe"] for r in rs)
    outs = sorted(r["out"] for r in rs)
    wins = [r for r in rs if r["out"] > 0]; losses = [r for r in rs if r["out"] < 0]
    pf = (sum(r['usd'] for r in wins)/abs(sum(r['usd'] for r in losses))) if (losses and sum(r['usd'] for r in losses) != 0) else 0
    caps = [r["out"]/((r["pe"]-1)*100) for r in rs if r["pe"] > 1.03 and r["out"] > 0]
    small = sum(1 for r in rs if r["pe"] <= 1.05)
    print(f"-- era {e}: n={len(rs)} WR={len(wins)/len(rs)*100:.0f}% PF={pf:.2f}")
    print(f"   peak/entry: med={st.median(pes):.3f} p25={pes[len(pes)//4]:.3f} p75={pes[3*len(pes)//4]:.3f} | peak<=1.05: {small}/{len(rs)} ({small/len(rs)*100:.0f}%)")
    print(f"   capture win dgn peak>3%: n={len(caps)} med={st.median(caps)*100 if caps else 0:.0f}%")
    mfe_small = [r for r in losses if r["pe"] <= 1.055]
    print(f"   loser dgn peak<=+5.5%: {len(mfe_small)}/{len(losses)} ({len(mfe_small)/len(losses)*100 if losses else 0:.0f}%) -> trail 10% bekerja sbg SL dekat -10%")
# counterfactual bounded (BATAS ATAS, bias peak-final -- bukan vonis)
print("== counterfactual trail T utk era LIVE (asumsi peak-final tercapai = bias OPTIMISTIS) ==")
for T in (0.05, 0.07, 0.10):
    tot = 0
    for r in recs:
        if r["era"] != "LIVE": continue
        tot += r["ein"] * ((1 - T) * r["pe"] - 1)
    print(f"  T={T*100:.0f}%: Sigma usd upper-bound={tot:+.1f}")
