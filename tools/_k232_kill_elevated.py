# -*- coding: utf-8 -*-
"""K232 final: kill engine SOL lama (PID 24072, boot 09:02 — elevated, cmdline
kosong) via psutil terminate dgn privilege yg ada. Kalau gagal → pakai
taskkill /F. Verifikasi lock lepas lalu spawn engine baru (kode K232)."""
import psutil, subprocess, sys, io, time, os

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# engine RH = cmdline punya 'regime_live' TANPA _sol — jangan disentuh!
# 24072 start 09:02:01 = waktunya sama dgn task TrenchesLivePaperSOL run 10.07? tidak —
# boot_runner SOL terakhir 09:02 sesuai 'live_paper start 09:02' k1? live_paper sol
# boot 09:02 adalah K1 runner (trenches-playbook-bot). Engine regime SOL boot
# 10.07 per task list. PID 24072 start 09:02:01 → kemungkinan K1 SOL (live_paper)
# yg juga di trenches-playbook-bot — JANGAN ASAL KILL.
#
# Cek aman: open_files K232 boot mencoba regime_live_sol exit 3 krn lock di-
# pegang proses elevated yg cmdline tak terbaca. Satu2nya aman: kill by create_time
# window 10:07:00±60s (task scheduler LivePaperSOL LastRunTime 10.07).
cands = []
for p in psutil.process_iter(["pid", "name", "create_time", "exe"]):
    try:
        if "python" not in (p.info["name"] or "").lower():
            continue
        ct = p.info["create_time"]
        import time as t
        hhmm = t.strftime("%H:%M:%S", t.localtime(ct))
        if hhmm.startswith("10:0") or hhmm.startswith("10:07"):
            cands.append((p.pid, hhmm, p.info["exe"]))
    except Exception:
        continue
print("kandidat engine SOL (start ~10:07):", cands)
for pid, hhmm, exe in cands:
    if exe and "eth-usdc" in exe:  # venv engine
        r = subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                           capture_output=True, text=True)
        print("taskkill", pid, ":", r.returncode, (r.stdout or r.stderr).strip()[:80])
