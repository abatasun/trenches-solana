# -*- coding: utf-8 -*-
"""K232: engine SOL HIDUP dimana? Cek lock file + log terbaru + scheduler task state.
Kalau engine mati total, trigger TrenchesLivePaperSOL start."""
import os, time, sys, io, subprocess
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

LOG = r"D:/bots/trenches-solana/logs/regime_live.log"
LOCK = r"D:/bots/trenches-solana/logs/regime_sol.lock"

mt = os.path.getmtime(LOG)
age = time.time() - mt
print(f"regime_live.log mtime age: {age/60:.1f} menit")
lock_content = open(LOCK).read().strip() if os.path.exists(LOCK) else "(tidak ada)"
print("lock:", lock_content)

if age > 30 * 60:
    print("log > 30 menit → engine mati. Trigger task TrenchesLivePaperSOL...")
    r = subprocess.run(["schtasks", "/Run", "/TN", "TrenchesLivePaperSOL"],
                       capture_output=True, text=True)
    print("schtasks /Run:", r.returncode, (r.stdout or r.stderr).strip()[:120])
else:
    print("engine masih hidup (log segar). Restart via kill proses python yang menulis log:")
    # fallback: coba WMIC utk cmdline (bypass powershell WMI issue)
    r = subprocess.run(["wmic", "process", "where", "name='python.exe'", "get",
                        "processid,commandline"], capture_output=True, text=True)
    for line in (r.stdout or "").splitlines():
        if "regime_live_sol" in line.lower():
            pid = line.strip().split()[-1]
            print("temukan engine PID:", pid)
            r2 = subprocess.run(["taskkill", "/F", "/PID", pid],
                                capture_output=True, text=True)
            print("taskkill:", r2.returncode, (r2.stdout or r2.stderr).strip()[:100])
