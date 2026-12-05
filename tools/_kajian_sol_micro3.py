# -*- coding: utf-8 -*-
# Kajian SOL micro-entry V2 (30/11): refresh kajian 29/11 dengan data terbaru.
# Fokus: distribusi entry C_POSTPUMP (sumber rugi 7d) + dose-response retrace
# + OOS split-waktu blok utuh (TRAIN = 27-29/11, OOS = 29-30/11) sesuai prereg.
# Read-only terhadap jurnal; output ke file teks.
import csv, json, re, time, pathlib, statistics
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
        retr = absorb = mcap = None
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
            "tok": tok[:10], "sym": s.get("symbol", ""),
            "entry_ts": b["_ts"], "exit_ts": s["_ts"],
            "out": f(s["outcome_pct"], 0.0), "usd": f(s.get("usd"), 0.0) or 0.0,
            "retr": retr, "absorb": absorb, "mcap": mcap,
            "hour": time.localtime(b["_ts"]).tm_hour,
            "hold_h": (s["_ts"] - b["_ts"]) / 3600,
            "regime": b.get("regime", ""),
        })

trades.sort(key=lambda t: t["entry_ts"])
p(f"total paired trades SOL: {len(trades)} | rentang {time.strftime('%d/%m', time.localtime(trades[0]['entry_ts']))} → {time.strftime('%d/%m %H:%M', time.localtime(trades[-1]['entry_ts']))}")

def stats(sel, label):
    if not sel:
        p(f"  {label}: kosong"); return
    outs = [t["out"] for t in sel]
    w = [o for o in outs if o > 0]; l = [o for o in outs if o <= 0]
    gl = abs(sum(l)); pf = (sum(w) / gl) if gl > 0 else float("inf")
    p(f"  {label}: n={len(sel)} WR={100*len(w)/len(sel):.0f}% PF={pf:.2f} Σusd={sum(t['usd'] for t in sel):+.2f}$ avg={sum(outs)/len(sel):+.2f}%")

# === 1) DOSE-RESPONSE retrace (semua regime) ===
p("")
p("== DOSE-RESPONSE retrace entry vs hasil (ALL) ==")
buckets = [(0, 40, "<40%"), (40, 55, "40-55"), (55, 65, "55-65"), (65, 75, "65-75"), (75, 86, "75-85"), (86, 101, ">=85")]
for lo, hi, nm in buckets:
    sel = [t for t in trades if t["retr"] is not None and lo <= t["retr"] < hi]
    stats(sel, f"retr {nm} ")

# === 2) C_POSTPUMP khusus ===
p("")
p("== C_POSTPUMP ONLY ==")
cpos = [t for t in trades if t["regime"] == "C_POSTPUMP"]
stats(cpos, "C_POSTPUMP total")
p("-- retrace buckets --")
for lo, hi, nm in buckets:
    sel = [t for t in cpos if t["retr"] is not None and lo <= t["retr"] < hi]
    stats(sel, f"retr {nm} ")
p("-- distribusi usd per close C_POSTPUMP --")
usds = sorted([t["usd"] for t in cpos])
if usds:
    p(f"  min={usds[0]:+.2f} p25={usds[len(usds)//4]:+.2f} med={usds[len(usds)//2]:+.2f} p75={usds[3*len(usds)//4]:+.2f} max={usds[-1]:+.2f}")
p("-- hold time C_POSTPUMP --")
holds = sorted(t["hold_h"] for t in cpos)
if holds:
    p(f"  med={holds[len(holds)//2]:.2f}h p90={holds[int(len(holds)*0.9)]:.2f}h max={holds[-1]:.2f}h | <30m: {sum(1 for h in holds if h < 0.5)}/{len(holds)}")
p("-- mcap entry C_POSTPUMP (kolom jurnal) --")
mcaps = [t["mcap"] for t in cpos if t["mcap"] is not None]
p(f"  terisi {len(mcaps)}/{len(cpos)}" + (f" | min={min(mcaps):,.0f} med={sorted(mcaps)[len(mcaps)//2]:,.0f} max={max(mcaps):,.0f}" if mcaps else ""))
p("-- per jam entry (WIB) C_POSTPUMP --")
byh = defaultdict(list)
for t in cpos: byh[t["hour"]].append(t["usd"])
for h in sorted(byh):
    v = byh[h]
    p(f"  jam {h:02d}: n={len(v)} Σ={sum(v):+.2f}$")

# === 3) SPLIT WAKTU BLOK UTUH (prereg: TRAIN=27-29/11, OOS=29-30/11) ===
p("")
p("== SPLIT WAKTU BLOK UTUH (TRAIN = s/d 29/11 12:00 WIB, OOS = sesudahnya) ==")
# cutoff 29/11 12:00 WIB = 05:00 UTC
CUT = 1795928400
train = [t for t in trades if t["entry_ts"] < CUT]
oos = [t for t in trades if t["entry_ts"] >= CUT]
p(f"TRAIN: {time.strftime('%d/%m %H:%M', time.localtime(train[0]['entry_ts'])) if train else '-'} → {time.strftime('%d/%m %H:%M', time.localtime(train[-1]['entry_ts'])) if train else '-'} | n={len(train)}")
stats(train, "TRAIN all")
stats([t for t in train if t["regime"] == "C_POSTPUMP"], "TRAIN C_POSTPUMP")
p(f"OOS: {time.strftime('%d/%m %H:%M', time.localtime(oos[0]['entry_ts'])) if oos else '-'} → {time.strftime('%d/%m %H:%M', time.localtime(oos[-1]['entry_ts'])) if oos else '-'} | n={len(oos)}")
stats(oos, "OOS all")
stats([t for t in oos if t["regime"] == "C_POSTPUMP"], "OOS C_POSTPUMP")

# gate kandidat di kedua split
for gname, pred in [("G1 blok retr<55", lambda t: not (t["retr"] is not None and t["retr"] < 55)),
                    ("G3 hanya 55<=retr<85", lambda t: t["retr"] is not None and 55 <= t["retr"] < 85)]:
    p(f"-- {gname} --")
    for nm, sel in [("TRAIN", train), ("OOS", oos)]:
        kept = [t for t in sel if pred(t)]
        blocked = [t for t in sel if not pred(t)]
        stats(kept, f"  {nm} kept n={len(kept)} (blokir Σ{sum(t['usd'] for t in blocked):+.2f}$)")

# === 4) majors vs micro (heuristik: mcap entry >= 100jt atau simbol majors) ===
p("")
p("== MAJORS vs MICRO (mcap>=100jt / simbol dikenal) ==")
MAJORS = {"RAY", "JTO", "JUP", "PYTH", "BONK", "WIF", "Bonk", "JLP"}
maj = [t for t in trades if (t["mcap"] and t["mcap"] >= 100_000_000) or t["sym"] in MAJORS]
mic = [t for t in trades if t not in maj]
stats(maj, "majors")
stats(mic, "micro")

pathlib.Path("D:/bots/_konsol_kajian_sol_v2.txt").write_text("\n".join(OUT), encoding="utf-8")
# juga refresh struktur data utk kajian
pathlib.Path("D:/bots/_kajian_sol_trades_v2.json").write_text(json.dumps(trades, indent=1), encoding="utf-8")
print("\n".join(OUT))
