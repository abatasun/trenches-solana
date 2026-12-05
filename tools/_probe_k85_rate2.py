# -*- coding: utf-8 -*-
"""Probe #2: siapa yang kena 429, seberapa sering, dan beban siklus K85."""
import collections
import os
import re

os.chdir(r"D:/bots/trenches-playbook-bot")
log = "logs/regime_live.log"
lines = open(log, encoding="utf-8", errors="replace").read().splitlines()
print("total baris log:", len(lines))

# 1) baris 429: host + jam
hosts = collections.Counter()
per_hour = collections.Counter()
samples = []
for l in lines:
    if "429" not in l:
        continue
    h = "dexscreener" if "dexscreener" in l.lower() else (
        "gmgn" if "gmgn" in l.lower() else ("gecko" if "gecko" in l.lower() else "lain"))
    hosts[h] += 1
    m = re.search(r"\[(\d\d):(\d\d)\]", l)
    if m:
        per_hour[f"{m.group(1)}:00"] += 1
    if len(samples) < 8:
        samples.append(l[:200])
print("== 429 per host ==", dict(hosts))
print("== 429 per jam ==", dict(sorted(per_hour.items())))
print("== contoh baris 429 ==")
for s in samples:
    print("  ", s)

# 2) baris 'rate' (konteks backoff/gate)
print("== contoh baris ber-'rate' ==")
n = 0
for l in reversed(lines):
    if "rate" in l.lower() and "429" not in l:
        print("  ", l[:200])
        n += 1
        if n >= 5:
            break

# 3) registry K85: masuk vs keluar, dan estimasi jumlah aktif
masuk = [l for l in lines if "masuk registry real-time SL" in l]
keluar = [l for l in lines if "keluar registry" in l or "keluar dari registry" in l]
print(f"registry K85: masuk={len(masuk)} keluar={len(keluar)} -> perkiraan aktif={len(masuk)-len(keluar)}")

# 4) apakah ada baris siklus/summary dari loop K85?
cyc = [l for l in lines if "SL watch loop" in l or "siklus K85" in l or "[K85] cek" in l]
print("baris siklus eksplisit:", len(cyc), cyc[-3:] if cyc else "")
