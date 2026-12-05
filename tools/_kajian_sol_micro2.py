# -*- coding: utf-8 -*-
# Kajian SOL micro-entry fase 2: split 50/50 per waktu + OOS test kandidat gate
# Perbaikan split: TRAIN = entry 27/11 s.d. 28/11 12:00, OOS = sisanya (bukan median
# yang bikin 50/50 arbitrer — user rule: split-waktu dgn blok utuh).
import json, time
from collections import defaultdict

trades = json.load(open("D:/bots/_kajian_sol_trades.json"))
OUT = []
def p(*a): OUT.append(" ".join(str(x) for x in a))
def f(v, d=None):
    try: return float(v)
    except Exception: return d

SPLIT = time.mktime(time.strptime("2026-11-28 12:00", "%Y-%m-%d %H:%M"))
train = [t for t in trades if t["entry_ts"] < SPLIT]
oos = [t for t in trades if t["entry_ts"] >= SPLIT]
p(f"split 28/11 12:00 → TRAIN n={len(train)} | OOS n={len(oos)}")

def stats(sel, label):
    if not sel:
        p(f"  {label}: kosong"); return None
    outs = [t["out"] for t in sel]
    w = [o for o in outs if o>0]; l = [o for o in outs if o<=0]
    gl = abs(sum(l)); pf = (sum(w)/gl) if gl>0 else float("inf")
    usd = sum(t["usd"] for t in sel)
    p(f"  {label}: n={len(sel)} WR={100*len(w)/len(sel):.0f}% PF={pf:.2f} Σ={sum(outs):+.1f}% ${usd:+.2f}")
    return {"n": len(sel), "pf": pf, "usd": usd}

p("")
p("== BASELINE ==")
stats(train, "TRAIN")
stats(oos, "OOS  ")

p("")
p("== DOSE-RESPONSE per split (retrace) ==")
buckets = [(0,55,"<55"),(55,75,"55-75"),(75,86,"75-85"),(86,101,">=85")]
for lo, hi, nm in buckets:
    for lab, grp in (("T", train), ("O", oos)):
        sel = [t for t in grp if t["retr"] is not None and lo <= t["retr"] < hi]
        stats(sel, f"[{lab}] retr {nm} ")

p("")
p("== kandidat gate (blok TRADE, bukan token) — TRAIN→OOS ==")
def sim(gate_fn, label):
    kept_t = [t for t in train if not gate_fn(t)]
    kept_o = [t for t in oos if not gate_fn(t)]
    blk_t = [t for t in train if gate_fn(t)]
    blk_o = [t for t in oos if gate_fn(t)]
    p(f"-- {label}")
    stats(kept_t, "  KEPT   TRAIN")
    stats(kept_o, "  KEPT   OOS  ")
    bt = sum(t["out"] for t in blk_t); bo = sum(t["out"] for t in blk_o)
    p(f"  blocked: TRAIN n={len(blk_t)} Σ={bt:+.1f}% | OOS n={len(blk_o)} Σ={bo:+.1f}%")

# G1: retrace <55% diblok (sinyal lemah — belum retrace cukup dalam)
sim(lambda t: t["retr"] is not None and t["retr"] < 55, "G1: blok retrace<55%")
# G2: retrace >=85% diblok (retrace ekstrem = token sudah hancur)
sim(lambda t: t["retr"] is not None and t["retr"] >= 85, "G2: blok retrace>=85%")
# G3: retrace <55 ATAU >=85 (hanya sweet spot 55-85)
sim(lambda t: (t["retr"] is not None and (t["retr"] < 55 or t["retr"] >= 85)), "G3: hanya 55<=retr<85")
# G4: jam 18-24 diblok (malam WIB = choppy)
sim(lambda t: 18 <= t["hour"] < 24, "G4: blok jam 18-24 WIB")

# perbandingan detail OOS: apa isi OOS yang rugi
p("")
p("== DETAIL OOS (semua trade, kronologis) ==")
for t in sorted(oos, key=lambda x: x["entry_ts"]):
    tt = time.strftime("%d/%m %H:%M", time.localtime(t["entry_ts"]))
    p(f"  {tt} {t['sym'][:12]:12} retr={t['retr']} absorb={t['absorb']} out={t['out']:+.1f}% ${t['usd']:+.2f} hold={t['hold_h']:.1f}j")

open("D:/bots/_konsol_kajian_sol2.txt","w",encoding="utf-8").write("\n".join(OUT))
print("written", len(OUT))
