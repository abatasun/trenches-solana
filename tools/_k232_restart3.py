# -*- coding: utf-8 -*-
"""K232 restart v3: engine hidup (PID di lock = 14160). Kill by PID dari lock.
Bat loop task scheduler restart dgn kode K232."""
import os, sys, io, time, subprocess
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

LOCK = r"D:/bots/trenches-solana/logs/regime_sol.lock"
LOG = r"D:/bots/trenches-solana/logs/regime_live.log"

pid = open(LOCK).read().strip()
print("lock PID:", pid)
if pid.isdigit():
    r = subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True, text=True)
    print("taskkill:", r.returncode, (r.stdout or r.stderr).strip()[:120])
time.sleep(2)
# verifikasi mati
try:
    os.kill(int(pid), 0)
    print("MASIH HIDUP?!")
except OSError:
    print("PID mati — bat loop akan restart dalam <15 menit dgn kode K232.")
