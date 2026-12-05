# -*- coding: utf-8 -*-
"""Verifikasi boot pasca-restart K85c: interval 90s, restore, error."""
import collections
import os
import re

os.chdir(r"D:/bots/trenches-playbook-bot")
lines = open("logs/regime_live.log", encoding="utf-8", errors="replace").read().splitlines()
print("total baris:", len(lines))

# temukan boot terakhir (baris 'Regime Engine v2' / 'watch loop aktif')
idx = None
for i in range(len(lines) - 1, -1, -1):
    if "real-time SL watch loop aktif" in lines[i]:
        idx = i
        break
print("boot terakhir di baris:", idx)
seg = lines[idx:idx + 60] if idx is not None else []
for l in seg[:35]:
    print("  ", l[:175])

print("== hitung pola di 400 baris terakhir ==")
tail = lines[-400:]
for pat in ("[K85] real-time SL watch loop aktif", "[K-P3]", "restore", "Traceback",
            "ERROR", "SL watch loop aktif (interval 90s)", "(interval 180s)"):
    n = sum(1 for l in tail if pat in l)
    print(f"  {pat!r}: {n}")

print("== distribusi error di segmen pasca-boot ==")
seg2 = lines[idx:] if idx is not None else []
err = collections.Counter()
for l in seg2:
    if "Traceback" in l or "ERROR" in l or "Exception" in l:
        err[l[:110]] += 1
print("  jumlah baris error pasca-boot:", sum(err.values()))
for k, v in list(err.most_common(5)):
    print(f"   {v}x {k}")
