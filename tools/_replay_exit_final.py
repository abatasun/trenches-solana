# -*- coding: utf-8 -*-
import csv, json, re, glob, statistics as st
def num(v):
    m = re.findall(r"-?\d+\.?\d*", str(v).replace(",", "")); return float(m[0]) if m else None
rows = list(csv.DictReader(open(r"D:/bots/trenches-playbook-bot/logs/regime_journal.csv", encoding="utf-8-sig", newline="")))
posisi={}
for r in rows:
    k=(r.get("event_kind") or ""); t=(r["token"] or "")[:16].lower()
    if k=="BUY":
        posisi.setdefault(t,{})["entry_px"]=num(r.get("price")); posisi.setdefault(t,{})["buy_ts"]=float(r["ts"]); posisi.setdefault(t,{})["sym"]=r.get("symbol")
    elif k=="SELL":
        p=posisi.setdefault(t,{})
        mfe=num(r.get("mfe_pct"))
        if mfe and mfe>=20:
            p["outcome_actual"]=num(r.get("outcome_pct")); p["mfe"]=mfe; p["sell_ts"]=float(r["ts"])

NOTIONAL=1000.0; EC=3.94
def replay(bars, bts, entry_px, tps, trail, tp_on_high=True):
    peak=entry_px; filled=set(); rem=1.0; pnl=0.0; last_c=entry_px
    for b in bars:
        ts,h,c=b[0],b[2],b[4]
        if ts<bts: continue
        last_c=c; peak=max(peak,h)
        for i,(gain,frac) in enumerate(tps):
            if i not in filled and h>=entry_px*(1+gain/100) if tp_on_high else c>=entry_px*(1+gain/100):
                filled.add(i); pnl+=rem*gain; rem=round(rem-frac,4)
        if rem>0 and c<peak*(1-trail/100):
            pnl+=rem*(c/entry_px-1)*100; rem=0; break
        if rem>0 and ts-bts>7*86400:
            pnl+=rem*(c/entry_px-1)*100; rem=0; break
    if rem>0: pnl+=rem*(last_c/entry_px-1)*100
    return pnl

SCEN={"S0 BASELINE":None,"S1 TP50@30+trail10":([(30,0.5)],10),"S2 TP50@50+trail10":([(50,0.5)],10),"S3 trail5":([],5),"S4 ladder30/60":([(30,1/3),(60,1/3)],10)}
res={}
n=0
for t,p in posisi.items():
    if "outcome_actual" not in p or not p.get("entry_px") or not p.get("buy_ts"): continue
    fs=glob.glob(rf"D:/bots/trenches-playbook-bot/logs/regime_state/{t}*.json")
    if not fs: continue
    bars_all=(json.load(open(fs[0],encoding="utf-8")).get("bars_4h") or [])
    bars=[b for b in bars_all if b[0]>=p["buy_ts"]]
    if len(bars)<2 or not (0.5<=bars[0][4]/p["entry_px"]<=2.0): continue
    peak=max(b[2] for b in bars)
    mfe_bars=(peak/p["entry_px"]-1)*100
    if not (0.8<=mfe_bars/p["mfe"]<=1.25) or abs(p["buy_ts"]-bars[0][0])>4*3600*3: continue
    n+=1
    cost=NOTIONAL*EC/100
    for name,spec in SCEN.items():
        if spec is None:
            net=p["outcome_actual"]/100*NOTIONAL-cost
        else:
            pct=replay(bars,p["buy_ts"],p["entry_px"],spec[0],spec[1])
            net=pct/100*NOTIONAL-cost
        res.setdefault(name,[]).append((net,p["mfe"]))
print(f"REPLAY VALID: n={n} posisi (bars terbukti mencakup entry+MFE)")
print(f"{'skenario':20s} {'net$':>8s} {'WR%':>6s} {'PF':>5s} {'medCapture':>11s}")
for name in SCEN:
    d=res.get(name) or []
    if not d: continue
    pnls=[x[0] for x in d]; wins=[x for x in pnls if x>0]; losses=[x for x in pnls if x<0]
    pf=sum(wins)/abs(sum(losses)) if wins and losses else float("inf")
    caps=[pnl/NOTIONAL*100/mfe*100 for pnl,mfe in d if mfe]
    print(f"{name:20s} {sum(pnls):+8,.0f} {len(wins)/len(pnls)*100:6.1f} {pf:5.2f} {st.median(caps):10.0f}%")
# sensitivitas pesimis (TP on close bukan high) utk S1&S4
for name,spec in [("S1 pesimis",([(30,0.5)],10)),("S4 pesimis",([(30,1/3),(60,1/3)],10))]:
    pnls=[]
    for t,p in posisi.items():
        if "outcome_actual" not in p or not p.get("entry_px") or not p.get("buy_ts"): continue
        fs=glob.glob(rf"D:/bots/trenches-playbook-bot/logs/regime_state/{t}*.json")
        if not fs: continue
        bars=[b for b in (json.load(open(fs[0],encoding="utf-8")).get("bars_4h") or []) if b[0]>=p["buy_ts"]]
        if len(bars)<2 or not (0.5<=bars[0][4]/p["entry_px"]<=2.0): continue
        peak=max(b[2] for b in bars); mfe_bars=(peak/p["entry_px"]-1)*100
        if not (0.8<=mfe_bars/p["mfe"]<=1.25) or abs(p["buy_ts"]-bars[0][0])>4*3600*3: continue
        pct=replay(bars,p["buy_ts"],p["entry_px"],spec[0],spec[1],tp_on_high=False)
        pnls.append(pct/100*NOTIONAL-NOTIONAL*EC/100)
    wins=[x for x in pnls if x>0]; losses=[x for x in pnls if x<0]
    pf=sum(wins)/abs(sum(losses)) if wins and losses else float("inf")
    print(f"{name:20s} {sum(pnls):+8,.0f} {len(wins)/len(pnls)*100:6.1f} {pf:5.2f}")
