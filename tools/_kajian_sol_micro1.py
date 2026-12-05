# -*- coding: utf-8 -*-
# Kajian SOL micro-entry: dose-response retrace/absorb/jam vs PnL + OOS split
# Data: jurnal SOL (entry_ctx + msg berisi [retrace X%, absorb N bar])
import csv, json, re, time, pathlib
from collections import defaultdict

OUT = []
def p(*a): OUT.append(" ".join(str(x) for x in a))
def f(v, d=None):
    try: return float(str(v).strip())
    except Exception: return d

J = pathlib.Path("D:/bots/trenches-solana/logs/regime_journal.csv")
rows = []
with open(J, encoding="utf-8-sig", errors="ignore") as fh:
    for r in csv.DictReader(fh):
        try: r["_ts"] = int(r.get("ts") or 0)
        except: continue
        rows.append(r)

# pairing BUY→SELL terakhir per token (dgn entry_ctx_json utk retrace/absorb)
by_tok = defaultdict(list)
for r in rows:
    by_tok[r["token"]].append(r)

trades = []
for tok, evs in by_tok.items():
    buys = sorted([e for e in evs if e["event_kind"]=="BUY"], key=lambda x: x["_ts"])
    sells = sorted([e for e in evs if e["event_kind"]=="SELL" and e.get("outcome_pct")], key=lambda x: x["_ts"])
    for s in sells:
        prior = [b for b in buys if b["_ts"] < s["_ts"]]
        if not prior: continue
        b = prior[-1]
        # retrace & absorb dari entry_ctx_json ATAU msg
        retr = absorb = None; mcap = None
        ctx = b.get("entry_ctx_json") or ""
        try:
            j = json.loads(ctx) if ctx else {}
            retr = f(j.get("retrace_pct")); absorb = f(j.get("absorb_bars")); mcap = f(j.get("mcap_usd"))
        except Exception:
            pass
        if retr is None:
            m = re.search(r"retrace ([\d.]+)%", b.get("msg") or "")
            if m: retr = float(m.group(1))
        if absorb is None:
            m = re.search(r"absorb (\d+) bar", b.get("msg") or "")
            if m: absorb = float(m.group(1))
        if mcap is None:
            m = re.search(r"mcap ([\d.]+)", b.get("msg") or "")
            if m: mcap = float(m.group(1))
        trades.append({
            "tok": tok[:10], "sym": s.get("symbol",""),
            "entry_ts": b["_ts"], "exit_ts": s["_ts"],
            "out": f(s["outcome_pct"]), "usd": f(s.get("usd"), 0) or 0.0,
            "retr": retr, "absorb": absorb, "mcap": mcap,
            "hour": time.localtime(b["_ts"]).tm_hour,
            "hold_h": (s["_ts"]-b["_ts"])/3600,
            "regime": b.get("regime",""),
        })

trades.sort(key=lambda t: t["entry_ts"])
p(f"total paired trades SOL: {len(trades)} | rentang {time.strftime('%d/%m', time.localtime(trades[0]['entry_ts']))} → {time.strftime('%d/%m %H:%M', time.localtime(trades[-1]['entry_ts']))}")

def stats(sel, label):
    if not sel:
        p(f"  {label}: kosong"); return
    outs = [t["out"] for t in sel]
    w = [o for o in outs if o>0]; l = [o for o in outs if o<=0]
    gl = abs(sum(l)); pf = (sum(w)/gl) if gl>0 else float("inf")
    p(f"  {label}: n={len(sel)} WR={100*len(w)/len(sel):.0f}% PF={pf:.2f} Σ={sum(outs):+.1f}% Σusd={sum(t['usd'] for t in sel):+.2f}$ avg={sum(outs)/len(sel):+.2f}%")

p("")
p("== DOSE-RESPONSE retrace entry vs hasil ==")
buckets = [(0,40,"<40%"),(40,55,"40-55"),(55,65,"55-65"),(65,75,"65-75"),(75,86,"75-85"),(86,101,">=85")]
for lo, hi, nm in buckets:
    sel = [t for t in trades if t["retr"] is not None and lo <= t["retr"] < hi]
    stats(sel, f"retr {nm} ")

p("")
p("== absorb_bars vs hasil ==")
for lo, hi, nm in ((0,2,"<2"),(2,4,"2-3"),(4,6,"4-5"),(6,99,">=6")):
    sel = [t for t in trades if t["absorb"] is not None and lo <= t["absorb"] < hi]
    stats(sel, f"absorb {nm} ")

p("")
p("== jam entry (WIB) vs hasil ==")
for lo, hi, nm in ((0,6,"00-06"),(6,12,"06-12"),(12,18,"12-18"),(18,24,"18-24")):
    sel = [t for t in trades if lo <= t["hour"] < hi]
    stats(sel, f"jam {nm} ")

p("")
p("== hold time vs hasil ==")
for lo, hi, nm in ((0,0.5,"<30m"),(0.5,1.5,"30-90m"),(1.5,4,"1.5-4j"),(4,99,">4j")):
    sel = [t for t in trades if lo <= t["hold_h"] < hi]
    stats(sel, f"hold {nm} ")

p("")
p("== mcap entry vs hasil ==")
for lo, hi, nm in ((0,3e4,"<30k"),(3e4,8e4,"30-80k"),(8e4,2e5,"80-200k"),(2e5,1e9,">200k")):
    sel = [t for t in trades if t["mcap"] is not None and lo <= t["mcap"] < hi]
    stats(sel, f"mcap {nm} ")

# SPLIT WAKTU utk OOS
p("")
p("== SPLIT WAKTU ==")
mid = trades[len(trades)//2]["entry_ts"]
p(f"split otomatis di median entry: {time.strftime('%d/%m %H:%M', time.localtime(mid))}")
train = [t for t in trades if t["entry_ts"] < mid]
oos = [t for t in trades if t["entry_ts"] >= mid]
stats(train, "TRAIN")
stats(oos, "OOS  ")

# simpan trades utk probe berikutnya
json.dump(trades, open("D:/bots/_kajian_sol_trades.json","w"))
open("D:/bots/_konsol_kajian_sol1.txt","w",encoding="utf-8").write("\n".join(OUT))
print("written", len(OUT))
