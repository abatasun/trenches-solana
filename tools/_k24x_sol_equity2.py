# -*- coding: utf-8 -*-
"""Equity playbook SOL v2: strategy_pos bisa None per-pool; cari pools yang
punya posisi + hitung realized dari last_closed_pos. Output -> out.txt
"""
import json, glob, io, sys, os
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
ST = r"D:/bots/trenches-solana/logs/regime_state"
files = glob.glob(ST + "/*.json")
n_pos = 0
rows = []
sample_keys = None
for fp in files:
    d = json.load(open(fp, encoding="utf-8"))
    if sample_keys is None:
        sample_keys = sorted(d.keys())
    sp = d.get("strategy_pos")
    if sp:
        n_pos += 1
        rows.append((os.path.basename(fp)[:14], d.get("symbol",""), sp))
print(f"pools={len(files)}  pools dgn strategy_pos={n_pos}")
print("keys:", sample_keys)
for tok, sym, sp in rows[:10]:
    s = json.dumps(sp)
    print(f"  {sym:12s} {tok} {s[:220]}")
