# -*- coding: utf-8 -*-
"""Probe read-only: pemanggil DexScreener, jumlah posisi terbuka, jejak siklus K85."""
import collections
import glob
import json
import os
import re

os.chdir(r"D:/bots/trenches-playbook-bot")

hits = collections.Counter()
for p in glob.glob("src/**/*.py", recursive=True):
    t = open(p, encoding="utf-8", errors="replace").read()
    n = len(re.findall(r"api\.dexscreener\.com", t))
    if n:
        hits[p] = n
print("== pemanggil api.dexscreener.com ==")
for k, v in hits.most_common():
    print(f"  {v}x  {k}")
print("total situs:", sum(hits.values()))

print("== state posisi ==")
cands = ["logs/regime_state.json"] + sorted(glob.glob("logs/regime_state/*.json"))
for f in cands:
    if os.path.exists(f):
        try:
            d = json.load(open(f, encoding="utf-8"))
            pos = d.get("positions") if isinstance(d, dict) else None
            if pos is not None:
                print(f"  {f}: positions={len(pos)}")
        except Exception as e:
            print("  ", f, "ERR", e)

print("== jejak [K85] di log ==")
log = "logs/regime_live.log"
if os.path.exists(log):
    lines = open(log, encoding="utf-8", errors="replace").read().splitlines()
    k85 = [l for l in lines[-6000:] if "[K85]" in l]
    print("  jumlah baris [K85]:", len(k85))
    for l in k85[-5:]:
        print("   ", l[:170])
else:
    print("  log tidak ada:", log)

print("== jejak rate-limit ==")
if os.path.exists(log):
    lines = open(log, encoding="utf-8", errors="replace").read().splitlines()
    for pat in ("429", "GMGN_BAN", "rate", "Terlalu banyak"):
        n = sum(1 for l in lines[-8000:] if pat.lower() in l.lower())
        print(f"  '{pat}': {n} baris (8000 terakhir)")
