# -*- coding: utf-8 -*-
"""K232 restart: cari & kill proses engine SOL by cwd (cmdline elevated terkunci),
lalu task scheduler 10-menit menyalakan ulang. Pola _k225_find_by_cwd.py."""
import psutil, time, os, sys, io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
targets = []
for p in psutil.process_iter(["pid", "name", "cwd", "cmdline"]):
    try:
        cwd = (p.info["cwd"] or "").lower()
        cl = " ".join(p.info["cmdline"] or []).lower()
        if "trenches-solana" in cwd and ("regime_live_sol" in cl or "regime_live" in cl):
            targets.append(p)
    except Exception:
        continue
print("target:", [(p.pid, p.info["name"]) for p in targets])
for p in targets:
    try:
        p.kill()
        print(f"killed {p.pid}")
    except Exception as e:
        print(f"kill {p.pid} gagal: {e}")
print("selesai — bat loop / task scheduler akan restart dgn kode K232.")
