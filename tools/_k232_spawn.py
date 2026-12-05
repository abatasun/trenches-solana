# -*- coding: utf-8 -*-
"""K232: spawn RUN_SOLANA.bat — DETACHED_PROCESS saja (tanpa NEW_CONSOLE)."""
import subprocess, time, os, sys, io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
DETACHED = 0x00000008
p = subprocess.Popen(
    ["cmd", "/c", r"D:\bots\trenches-playbook-bot\RUN_SOLANA.bat"],
    creationflags=DETACHED,
    close_fds=True)
print("spawned Popen pid", p.pid)
time.sleep(25)
lock = open(r"D:\bots\trenches-solana\logs\regime_sol.lock").read().strip()
print("lock sekarang:", lock)
age = (time.time() - os.path.getmtime(r"D:\bots\trenches-solana\logs\regime_live.log")) / 60
print("log age menit:", round(age, 1))
