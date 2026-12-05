# -*- coding: utf-8 -*-
"""K232 start engine SOL sekarang (task trigger 10.57 — cek dulu status, kalau
belum jalan juga, /Run manual)."""
import subprocess, sys, io, time, os
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

LOG = r"D:/bots/trenches-solana/logs/regime_live.log"
age = (time.time() - os.path.getmtime(LOG)) / 60
print(f"umur log: {age:.1f} menit")
if age > 3:
    print("task belum menyalakan engine → /Run manual")
    r = subprocess.run(["schtasks", "/Run", "/TN", "TrenchesLivePaperSOL"],
                       capture_output=True, text=True)
    print("schtasks /Run:", r.returncode, (r.stdout or r.stderr).strip()[:120])
else:
    print("engine sudah hidup dgn kode baru.")
