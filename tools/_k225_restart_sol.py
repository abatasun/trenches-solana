# -*- coding: utf-8 -*-
"""_k225_restart_sol.py — stop engine regime_live_sol SAJA (bukan RH)."""
import sys
import psutil

pids = []
for p in psutil.process_iter(["pid", "cmdline"]):
    try:
        cl = " ".join(p.info["cmdline"] or [])
        if "regime_live_sol" in cl and "python" in cl.lower():
            pids.append(p.info["pid"])
    except Exception:
        pass
print("engine SOL pids:", pids)
for pid in pids:
    try:
        psutil.Process(pid).terminate()
        print("term", pid)
    except Exception as e:
        print("err", pid, e)
        sys.exit(3)
print("done")
