# -*- coding: utf-8 -*-
"""K232: start engine SOL via schtasks /End dulu (reset state Running), lalu /Run.
Kalau masih tak jalan juga, jalankan RUN_SOLANA.bat detached."""
import subprocess, sys, io, os, time
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

r1 = subprocess.run(["schtasks", "/End", "/TN", "TrenchesLivePaperSOL"],
                    capture_output=True, text=True)
print("/End:", r1.returncode, (r1.stdout or r1.stderr).strip()[:100])
time.sleep(3)
r2 = subprocess.run(["schtasks", "/Run", "/TN", "TrenchesLivePaperSOL"],
                    capture_output=True, text=True)
print("/Run:", r2.returncode, (r2.stdout or r2.stderr).strip()[:100])
