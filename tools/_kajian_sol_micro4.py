# -*- coding: utf-8 -*-
# Bucket mcap ENTRY (kolom mcap_usd baris BUY) vs hasil close — dasar uji floor C_POSTPUMP.
# Pairing FIFO sederhana per token (BUY terakhir sebelum SELL). Read-only.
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
        except Exception: continue
        rows.append(r)

by_tok = defaultdict(list)
for r in rows:
    by_tok[r["token"]].append(r)

trades = []
for tok, evs in by_tok.items():
    buys = sorted([e for e in evs if e["event_kind"] == "BUY"], key=lambda x: x["_ts"])
    sells = sorted([e for e in evs if e["event_kind"] == "SELL" and e.get("outcome_pct")], key=lambda x: x["_ts"])
    for s in sells:
        prior = [b for b in buys if b["_ts"] < s["_ts"]]
        if not prior: continue
        b = prior[-1]
        mcap = f(b.get("mcap_usd"))
        retr = f(b.get("retrace_pct"))
        if retr is None:
            m = re.search(r"retrace ([\d.]+)%", b.get("msg") or "")
            if m: retr = float(m.group(1))
        trades.append({
            "sym": s.get("symbol", ""), "entry_ts": b["_ts"], "exit_ts": s["_ts"],
            "out": f(s["outcome_pct"], 0.0), "usd": f(s.get("usd"), 0.0) or 0.0,
            "mcap": mcap, "retr": retr, "regime": b.get("regime", ""),
        })

trades.sort(key=lambda t: t["entry_ts"])
p(f"paired: {len(trades)} | mcap terisi: {sum(1 for t in trades if t['mcap'] is not None)}")

def stats(sel, label):
    if not sel:
        p(f"  {label}: kosong"); return
    outs = [t["out"] for t in sel]
    w = [o for o in outs if o > 0]; l = [o for o in outs if o <= 0]
    gl = abs(sum(l)); pf = (sum(w) / gl) if gl > 0 else float("inf")
    p(f"  {label}: n={len(sel)} WR={100*len(w)/len(sel):.0f}% PF={pf:.2f} Σusd={sum(t['usd'] for t in sel):+.2f}$ avg={sum(outs)/len(sel):+.2f}%")

CUT = 1795928400  # 29/11 12:00 WIB
p("")
p("== BUCKET mcap ENTRY (ALL regime, kolom mcap_usd BUY) ==")
buckets = [(0, 50_000, "<50k"), (50_000, 105_000, "50-105k"), (105_000, 200_000, "105-200k"),
           (200_000, 500_000, "200-500k"), (500_000, 2_000_000, "500k-2jt"), (2_000_000, 1e18, ">=2jt")]
for lo, hi, nm in buckets:
    sel = [t for t in trades if t["mcap"] is not None and lo <= t["mcap"] < hi]
    stats(sel, f"mcap {nm}")
    stats([t for t in sel if t["entry_ts"] < CUT], f"     TRAIN")
    stats([t for t in sel if t["entry_ts"] >= CUT], f"     OOS  ")

p("")
p("== SAMA, C_POSTPUMP only ==")
cp = [t for t in trades if t["regime"] == "C_POSTPUMP"]
for lo, hi, nm in buckets:
    sel = [t for t in cp if t["mcap"] is not None and lo <= t["mcap"] < hi]
    stats(sel, f"mcap {nm}")
    stats([t for t in sel if t["entry_ts"] < CUT], f"     TRAIN")
    stats([t for t in sel if t["entry_ts"] >= CUT], f"     OOS  ")

p("")
p("== SIMULASI FLOOR mcap (blok entry di bawah floor) ==")
for floor in [50_000, 105_000, 200_000, 500_000]:
    p(f"-- floor ${floor:,.0f} --")
    for nm, sel in [("TRAIN", [t for t in trades if t["entry_ts"] < CUT]),
                    ("OOS  ", [t for t in trades if t["entry_ts"] >= CUT])]:
        kept = [t for t in sel if t["mcap"] is None or t["mcap"] >= floor]
        blocked = [t for t in sel if t["mcap"] is not None and t["mcap"] < floor]
        stats(kept, f"{nm} kept (blokir Σ{sum(t['usd'] for t in blocked):+.2f}$ n={len(blocked)})")

pathlib.Path("D:/bots/_konsol_kajian_sol_v3.txt").write_text("\n".join(OUT), encoding="utf-8")
print("\n".join(OUT))
