# -*- coding: utf-8 -*-
"""_k167_restart.py — stop engine regime_live (psutil census, pola tg_bot)."""
import sys
import psutil

pids = []
for p in psutil.process_iter(["pid", "cmdline"]):
    try:
        cl = " ".join(p.info["cmdline"] or [])
        if "regime_live" in cl and "python" in cl.lower():
            pids.append(p.info["pid"])
    except Exception:
        pass
print("engine pids:", pids)
for pid in pids:
    try:
        psutil.Process(pid).terminate()
        print("term", pid)
    except Exception as e:
        print("err", pid, e)
print("done")
