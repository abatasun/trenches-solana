# -*- coding: utf-8 -*-
"""Audit kinerja playbook paper SOL — bagian 2: equity anchor live_paper (K211b),
status kajian micro-entry vs data baru, counterfactual G1.
Output -> _k24x_sol_audit2_out.txt
"""
import csv, io, sys, re, json, glob, os
from collections import defaultdict
from datetime import datetime, timezone, timedelta

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
WIB = timezone(timedelta(hours=7))
BASE = r"D:/bots/trenches-solana"

# ---------- 1. equity anchor live_paper (K211b): cari log 'live_paper start' / 'cycle done' ----------
print("== equity anchor live_paper K211b (logs/k1_console.log di repo playbook) ==")
lp = r"D:/bots/trenches-playbook-bot/logs/k1_console.log"
if os.path.exists(lp):
    starts = 0
    with open(lp, encoding="utf-8", errors="ignore") as f:
        for line in f:
            if "live_paper start" in line:
                starts += 1
    print(f"  'live_paper start' count: {starts}")
else:
    print("  k1_console.log tidak ada")

# ---------- 2. counterfactual G1 (blok retr<55%) di data penuh ----------
buys = {}
exits = []
with open(BASE + "/logs/regime_journal.csv", encoding="utf-8-sig", errors="ignore") as f:
    for r in csv.DictReader(f):
        k = (r.get("event_kind") or "").strip()
        t = (r.get("token") or "").strip().lower()
        ts = int(float(r.get("ts") or 0))
        if k == "BUY":
            msg = r.get("msg") or ""
            m = re.search(r"retrace ([0-9.]+)%", msg)
            try:
                mc = float(r.get("mcap_usd") or 0)
            except Exception:
                mc = 0
            buys.setdefault(t, []).append((ts, float(m.group(1)) if m else None, mc, r.get("regime") or "", float(r.get("usd") or 0)))
        elif k == "SELL":
            exits.append((ts, t, float(r.get("usd") or 0)))

def stats(v):
    n = len(v)
    net = sum(v)
    w = [x for x in v if x > 0]
    l = [-x for x in v if x < 0]
    pf = (sum(w) / sum(l)) if l and sum(l) > 0 else float("inf")
    wr = len(w) / n * 100 if n else 0
    return n, net, pf, wr

# split waktu: TRAIN = 27/11-01/12, OOS = 02/12-05/12 (blok utuh, ~sejajar kajian sebelumnya)
CUT = int(datetime(2026, 12, 2, 0, 0, tzinfo=WIB).timestamp())
paired = []
for ts, t, usd in exits:
    cand = [b for b in buys.get(t, []) if b[0] <= ts]
    if not cand:
        continue
    b = cand[-1]
    paired.append((ts, usd, b[1]))

for label, lo, hi in [("TRAIN (27/11-01/12)", 0, CUT), ("OOS (02/12-05/12)", CUT, 9**18)]:
    sel = [p for p in paired if lo <= p[0] < hi]
    allv = [p[1] for p in sel]
    kept = [p[1] for p in sel if not (p[2] is not None and p[2] < 55)]
    blocked = [p[1] for p in sel if p[2] is not None and p[2] < 55]
    n0, net0, pf0, wr0 = stats(allv)
    nk, netk, pfk, wrk = stats(kept)
    print(f"\n== G1 split {label} ==")
    pfs = lambda pf: "inf" if pf == float("inf") else f"{pf:.2f}"
    print(f"  semua : n={n0} net=${net0:+.2f} PF={pfs(pf0)} WR={wr0:.0f}%")
    print(f"  kept  : n={nk} net=${netk:+.2f} PF={pfs(pfk)} WR={wrk:.0f}%")
    print(f"  blocked (retr<55): n={len(blocked)} Σ=${sum(blocked):+.2f}  (positif = gate MEMBURUKKAN)")

# ---------- 3. cek jsonl shadow K227 whale ----------
print("\n== K227 whale shadow jsonl ==")
for pat in ["regime_seller_exhaustion_gt.jsonl"]:
    fp = BASE + "/logs/" + pat
    if os.path.exists(fp):
        n = 0
        nwhale = 0
        with open(fp, encoding="utf-8", errors="ignore") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                n += 1
                if any(k.startswith("whale") for k in d):
                    nwhale += 1
        print(f"  {pat}: {n} baris ({nwhale} dgn field whale)")
    else:
        print(f"  {pat}: TIDAK ADA")
