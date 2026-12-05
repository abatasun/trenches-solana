# -*- coding: utf-8 -*-
"""K232: engine SOL mati total — jalankan runner via python langsung (foreground
background-process Hermes). Runner loop sendiri; watchdog task scheduler tidak
diperlukan utk start sekarang."""
import subprocess, sys, os, time, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
PY = r"D:\bots\eth-usdc-base-bot\.venv\Scripts\python.exe"
os.chdir(r"D:\bots\trenches-solana")
env = dict(os.environ, TRENCHES_NETWORK="solana")
p = subprocess.Popen([PY, "-X", "utf8", "-u", "-m", "regime_live_sol"],
                     stdout=open(r"D:\bots\trenches-solana\logs\k232_boot.log", "ab"),
                     stderr=subprocess.STDOUT, env=env)
print("engine pid:", p.pid)
time.sleep(20)
lock = open(r"D:\bots\trenches-solana\logs\regime_sol.lock").read().strip()
print("lock:", lock)
tail = open(r"D:\bots\trenches-solana\logs\k232_boot.log", errors="ignore").read()[-300:]
print("boot log tail:", tail)
