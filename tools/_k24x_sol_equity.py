# -*- coding: utf-8 -*-
"""Equity ground truth playbook SOL: jumlah equity per-pool state file regime_state.
Satu pool = akun paper $1.000 sendiri (sama dgn semantik live_journal playbook RH).
Output -> _k24x_sol_equity_out.txt
"""
import json, glob, io, sys, os
from datetime import datetime, timezone, timedelta

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
WIB = timezone(timedelta(hours=7))
ST = r"D:/bots/trenches-solana/logs/regime_state"

files = glob.glob(ST + "/*.json")
print(f"state files: {len(files)}")

tot_cap = 0.0
tot_mkv = 0.0
open_pos = []
no_pos = 0
for fp in files:
    try:
        d = json.load(open(fp, encoding="utf-8"))
    except Exception as e:
        print(f"  !! parse fail {os.path.basename(fp)}: {e}")
        continue
    cap = d.get("capital")
    pos = d.get("position") or {}
    if cap is None:
        continue
    tot_cap += float(cap)
    units = float(pos.get("units") or 0)
    if units > 0:
        mark = float(pos.get("mark") or pos.get("last_price") or 0)
        cost = float(pos.get("cost_usd") or 0)
        mkv = units * mark if mark else cost
        tot_mkv += mkv
        open_pos.append((os.path.basename(fp).replace(".json", "")[:12], cap, units, mark, cost, mkv))
    else:
        no_pos += 1

print(f"pool dgn capital field: {len(files)}")
print(f"total capital (cash) : ${tot_cap:,.2f}")
print(f"total mark-to-market : ${tot_mkv:,.2f}")
print(f"EQUITY TOTAL         : ${tot_cap + tot_mkv:,.2f}  (vs modal {len(files)}x$1000 = ${len(files)*1000:,})")
print(f"pools flat (tanpa posisi): {no_pos}")
print()
print("posisi open (token, cash_sisa, units, mark, cost_usd, mkv):")
for tok, cap, u, m, c, mkv in sorted(open_pos, key=lambda x: -(x[5]-x[4])):
    print(f"  {tok} cash=${cap:8.2f} units={u:.4f} mark=${m:.8f} cost=${c:7.2f} mkv=${mkv:8.2f} unreal=${mkv-c:+8.2f}")

# sample struktur satu state file
if files:
    d = json.load(open(files[0], encoding="utf-8"))
    print("\ncontoh keys:", sorted(d.keys()))
