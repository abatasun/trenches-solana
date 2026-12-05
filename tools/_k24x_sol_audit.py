# -*- coding: utf-8 -*-
"""Audit kinerja playbook paper SOL (regime_journal.csv lane Solana).
Semantik kolom: event_kind BUY/SELL/NOTE; usd = PnL dolar per exit (SELL);
outcome_pct = % per exit; mfe_pct di kolom mfe_pct; entry cost di entry_cost_pct.
Token SOL = tanpa prefix 0x. Output -> _k24x_sol_audit_out.txt
"""
import csv, sys, io
from datetime import datetime, timezone, timedelta
from collections import defaultdict

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

WIB = timezone(timedelta(hours=7))
J = r"D:/bots/trenches-solana/logs/regime_journal.csv"
CUT_ERA = None  # era split nanti dari git log

rows = []
with open(J, encoding="utf-8-sig", newline="") as f:
    for r in csv.DictReader(f):
        rows.append(r)

def fnum(s):
    try:
        return float(s)
    except Exception:
        return 0.0

def is_sol(tok):
    return not tok.startswith("0x")

def ts_wib(s):
    try:
        t = float(s)
        if t <= 0:
            return None
        return datetime.fromtimestamp(t, WIB)
    except Exception:
        return None

buys = [r for r in rows if r["event_kind"] == "BUY" and is_sol(r["token"])]
sells = [r for r in rows if r["event_kind"] == "SELL" and is_sol(r["token"])]
notes = [r for r in rows if r["event_kind"] == "NOTE" and is_sol(r["token"])]
skips = [r for r in notes if "SKIP" in (r.get("msg") or "")]

print(f"total rows={len(rows)}  SOL-only: BUY={len(buys)} SELL={len(sells)} NOTE={len(notes)} (SKIP={len(skips)})")
if rows:
    t0 = ts_wib(rows[0]["ts"]); t1 = ts_wib(rows[-1]["ts"])
    print(f"rentang jurnal: {t0} -> {t1} WIB")

# ---- agregat per SELL (satu SELL = satu exit; exit penuh setelah tranche) ----
exit_rows = []
for r in sells:
    usd = fnum(r["usd"])
    pct = fnum(r["outcome_pct"])
    ts = ts_wib(r["ts"])
    exit_rows.append({
        "ts": ts, "token": r["token"], "sym": r.get("symbol") or "",
        "usd": usd, "pct": pct, "reason": (r.get("exit_reason") or "").strip(),
        "msg": r.get("msg") or "", "mfe": fnum(r.get("mfe_pct")),
        "regime": r.get("regime") or "",
    })

exit_rows.sort(key=lambda x: x["ts"] or datetime(1970,1,1,tzinfo=WIB))

def agg(rs):
    n = len(rs)
    wins = [x for x in rs if x["usd"] > 0]
    loses = [x for x in rs if x["usd"] < 0]
    gw = sum(x["usd"] for x in wins); gl = abs(sum(x["usd"] for x in loses))
    pf = (gw / gl) if gl > 0 else float("inf")
    return {
        "n": n, "wr": (len(wins)/n*100) if n else 0,
        "net": sum(x["usd"] for x in rs), "pf": pf,
        "avg_w": (gw/len(wins)) if wins else 0,
        "avg_l": (gl/len(loses)) if loses else 0,
        "worst": min((x["usd"] for x in rs), default=0),
        "best": max((x["usd"] for x in rs), default=0),
    }

def fmt(a):
    pfs = "inf" if a["pf"] == float("inf") else f"{a['pf']:.2f}"
    return (f"n={a['n']:3d} WR={a['wr']:.0f}% net=${a['net']:+,.2f} PF={pfs} "
            f"avgW=${a['avg_w']:+,.2f} avgL=${a['avg_l']:+,.2f} worst=${a['worst']:+,.2f}")

a_all = agg(exit_rows)
print("\n== TOTAL (semua exit SOL, full jurnal) ==")
print(fmt(a_all))

# ---- anti-jackpot: ex top-1 / top-2 ----
by_usd = sorted(exit_rows, key=lambda x: -x["usd"])
for k in (1, 2):
    rest = by_usd[k:]
    if rest:
        a = agg(rest)
        top_share = sum(x['usd'] for x in by_usd[:k]) / a_all['net'] * 100 if a_all['net'] else 0
        print(f"\n== ex top-{k} (share top{k}={top_share:.0f}% dari net) ==")
        print(fmt(a))

# ---- exit-reason mix ----
print("\n== exit-reason mix ==")
by_reason = defaultdict(list)
for x in exit_rows:
    key = x["reason"] or ("?" if "reason" not in x else "?")
    # fallback: parse dari msg
    if not key:
        m = x["msg"]
        if "TP" in m: key = "TP"
        elif "SL" in m: key = "SL"
        elif "TIME" in m: key = "TIME"
        elif "DEATH" in m or "drawdown" in m.lower(): key = "DEATH"
        elif "trail" in m.lower(): key = "TRAIL"
        else: key = "?"
    by_reason[key].append(x)
for k, rs in sorted(by_reason.items(), key=lambda kv: -len(kv[1])):
    a = agg(rs)
    print(f"  {k:22s} {fmt(a)}")

# ---- era: engine SOL live 27/11; floor K226 dst. split sederhana per minggu ----
print("\n== per hari (WIB) ==")
by_day = defaultdict(list)
for x in exit_rows:
    by_day[x["ts"].strftime("%d/%m")].append(x)
for k in sorted(by_day, key=lambda d: datetime.strptime(d + "/2026", "%d/%m/%Y")):
    print(f"  {k}  {fmt(agg(by_day[k]))}")

# ---- window: 7 hari terakhir vs sebelumnya ----
if exit_rows and exit_rows[-1]["ts"]:
    t_end = exit_rows[-1]["ts"]
    t_cut = t_end - timedelta(days=7)
    recent = [x for x in exit_rows if x["ts"] >= t_cut]
    older = [x for x in exit_rows if x["ts"] < t_cut]
    print(f"\n== window 7d terakhir (>= {t_cut:%d/%m %H:%M}) ==")
    print(fmt(agg(recent)))
    print("== sebelum 7d terakhir ==")
    if older: print(fmt(agg(older)))
    else: print("  (kosong)")

# ---- top winner / loser ----
print("\n== top-5 winner ==")
for x in by_usd[:5]:
    print(f"  {x['ts']:%d/%m %H:%M} {x['sym'][:12]:12s} {x['usd']:+9.2f} ({x['pct']:+6.1f}%) {x['reason'] or x['msg'][:40]}")
print("== top-5 loser ==")
for x in by_usd[-5:]:
    print(f"  {x['ts']:%d/%m %H:%M} {x['sym'][:12]:12s} {x['usd']:+9.2f} ({x['pct']:+6.1f}%) {x['reason'] or x['msg'][:40]}")

# ---- hold time: BUY pertama token -> SELL terakhir token ----
first_buy = {}
for r in buys:
    t = ts_wib(r["ts"])
    if t:
        tok = r["token"]
        if tok not in first_buy or t < first_buy[tok]:
            first_buy[tok] = t
holds = []
for x in exit_rows:
    fb = first_buy.get(x["token"])
    if fb and x["ts"]:
        holds.append(((x["ts"] - fb).total_seconds()/3600, x))
med_h = sorted(h for h, _ in holds)
if med_h:
    print(f"\nhold: med={med_h[len(med_h)//2]:.2f}j  <1j={sum(1 for h in med_h if h<1)}  1-4j={sum(1 for h in med_h if 1<=h<4)}  >=4j={sum(1 for h in med_h if h>=4)}  (n={len(med_h)})")

# ---- regime mix ----
print("\n== per regime entry ==")
by_reg = defaultdict(list)
for x in exit_rows:
    by_reg[x["regime"] or "?"].append(x)
for k, rs in sorted(by_reg.items(), key=lambda kv: -len(kv[1])):
    print(f"  {k:14s} {fmt(agg(rs))}")

# ---- posisi open sekarang (state files) ----
import os, glob, json
st_dir = r"D:/bots/trenches-playbook-bot/logs/live_state"
# NB: ini state live_journal (lane lama). Engine regime: cek open dari pasangan BUY-SELL belum closed
sells_tok = defaultdict(int)
for x in exit_rows:
    sells_tok[x["token"]] += 1
open_toks = []
for r in buys:
    if sells_tok[r["token"]] == 0 and r["token"] not in [o[0] for o in open_toks]:
        t = ts_wib(r["ts"])
        open_toks.append((r["token"], r.get("symbol") or "", t, fnum(r["usd"])))
print(f"\n== BUY tanpa SELL (kandidat open / writeoff) ==")
for tok, sym, t, u in open_toks:
    print(f"  {t} {sym[:12]:12s} {tok[:10]} entry_usd={u:.0f}")
