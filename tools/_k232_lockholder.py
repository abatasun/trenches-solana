# -*- coding: utf-8 -*-
"""K232: temukan pemegang file lock regime_sol.lock (File Share Scan via psutil)."""
import psutil, sys, io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
TARGET = "regime_sol.lock"
hits = []
for p in psutil.process_iter(["pid", "name"]):
    try:
        for f in p.open_files():
            if TARGET in (f.path or ""):
                hits.append((p.pid, p.info["name"], f.path))
    except Exception:
        continue
print("pemegang lock:", hits if hits else "TIDAK KETEMU via open_files")
# fallback: python processes dgn cmdline regime (elevated cmdline mungkin kosong)
for p in psutil.process_iter(["pid", "name", "cmdline"]):
    try:
        if "python" in (p.info["name"] or "").lower():
            cl = " ".join(p.info["cmdline"] or [])
            if cl:
                print(p.pid, "::", cl[:100])
    except Exception:
        continue
