# -*- coding: utf-8 -*-
"""Audit playbook paper SOL (K211b): runner live_paper rolling $1.000.
Sumber: logs/live_paper_solana.log (equity anchor 'cycle done') + live_journal.csv.
Vonis angka = equity terakhir yang valid, BUKAN counter per-boot.
Output -> _k24x_sol_livepaper_out.txt
"""
import csv, io, sys, re, os
from collections import defaultdict
from datetime import datetime, timezone, timedelta

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
WIB = timezone(timedelta(hours=7))
BASE = r"D:/bots/trenches-playbook-bot"
LOG = BASE + "/logs/live_paper_solana.log"
JRNL = BASE + "/logs/live_journal.csv"

# ---- 1. equity anchor: baris 'cycle done' terakhir yang pnl != 0 (dalam 90 menit) ----
last_cycle = None   # (datetime, equity, pnl)
last_nonzero = None
n_cycle = 0
with open(LOG, encoding="utf-8", errors="ignore") as f:
    for line in f:
        m = re.search(r"\[(\d{2}:\d{2}:\d{2})\] cycle done.*equity=\$([\d,\.]+) \| pnl=\$(-?[\d,\.]+)", line)
        if not m:
            continue
        n_cycle += 1
        t = m.group(1)
        eq = float(m.group(2).replace(",", ""))
        pnl = float(m.group(3).replace(",", ""))
        last_cycle = (t, eq, pnl)
        if pnl != 0:
            last_nonzero = (t, eq, pnl)
print("== runner live_paper SOL rolling (K211b) ==")
print(f"baris 'cycle done': {n_cycle}")
print(f"cycle terakhir     : {last_cycle}")
print(f"cycle pnl!=0 terakhir: {last_nonzero}")

# tanggal log terakhir utk konteks (baris '===== run %DATE%' di k1_console beda file; pakai live_paper start)
starts = []
with open(LOG, encoding="utf-8", errors="ignore") as f:
    for line in f:
        m = re.search(r"live_paper start (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", line)
        if m:
            starts.append(datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
print(f"boot count: {len(starts)}, boot pertama {starts[0]}, boot terakhir {starts[-1]} (WIB)")

# ---- 2. jurnal live_journal.csv: trades SELL per tanggal ----
# kontrak usd: SELL = delta per event (negatif absolut utk SL, positif utk TP/time);
# realisasi antar-boot dijahit via equity anchor — di sini kita rekap per event utk WR/PF.
rows = []
with open(JRNL, encoding="utf-8-sig", errors="ignore") as f:
    for r in csv.DictReader(f):
        k = (r.get("kind") or "").strip()
        tok = (r.get("token") or "")[:12]
        try:
            usd = float(r.get("usd") or 0)
        except Exception:
            usd = 0.0
        try:
            ts = int(float(r.get("ts") or 0))
        except Exception:
            ts = 0
        if k in ("BUY_TRANCHE", "SELL_SL", "SELL_TP", "SELL_TIME", "SELL_FULL", "WRITEOFF", "NOTE"):
            rows.append((ts, k, tok, usd, (r.get("msg") or "")[:80]))

sells = [r for r in rows if r[1].startswith("SELL") or r[1] == "WRITEOFF"]
buys = [r for r in rows if r[1] == "BUY_TRANCHE"]
print(f"\n== jurnal live_journal.csv ==")
print(f"BUY_TRANCHE={len(buys)}  SELL/WRITEOFF={len(sells)}")

# exkl dual token invalid era (EXIT_UNKNOWN) sesuai jurnal NOTE
excl = {"6SyCrkBegBRN", "3C5YE97HADPD"}
def tok12(t):
    return t[:12]
sel_sells = [r for r in sells if tok12(r[2]) not in excl]
print(f"SELL dihitung (excl era-invalid 6SyC/3C5Y): {len(sel_sells)}")
w = [r[3] for r in sel_sells if r[3] > 0]
l = [-r[3] for r in sel_sells if r[3] < 0]
pf = (sum(w) / sum(l)) if l and sum(l) > 0 else float("inf")
print(f"WR={len(w)}/{len(sel_sells)}={len(w)/len(sel_sells)*100:.0f}%  Σ=${sum(r[3] for r in sel_sells):+,.2f}  PF={pf:.2f}  grossW=${sum(w):+,.2f} grossL=-${sum(l):,.2f}")
print("\nper exit:")
for r in sel_sells:
    dt = datetime.fromtimestamp(r[0], WIB).strftime("%d/%m %H:%M") if r[0] else "??"
    print(f"  {dt} {r[1]:11s} {r[2]} {r[3]:+9.2f}  {r[4]}")

# ---- 3. usd counter per boot → total realisasi via jahitan (Σ per boot segmen positif) ----
# kontrak K211b: kolom usd = counter per boot. Nilai absolut event = selisih antar baris dlm boot yang sama.
print("\n== cek kontrak counter per-boot (naik-turun dlm boot) ==")
prev = 0.0
boot_val = []
for r in sel_sells:
    v = r[3]
    if v < 0:
        boot_val.append(("ABS", v))
    else:
        pass
print("(kontras dgn equity anchor di atas — equity anchor = sumber vonis)")
