# -*- coding: utf-8 -*-
"""K232 status: engine python dgn cmdline regime_live_sol TIDAK terlihat via
psutil cmdline (elevated). Pakai start-time + lock age utk identifikasi."""
import psutil, time, sys, io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
lock_age_min = (time.time() - __import__("os").path.getmtime(
    "logs/regime_sol.lock")) / 60.0
log_age_min = (time.time() - __import__("os").path.getmtime(
    "logs/regime_live.log")) / 60.0
print(f"lock age: {lock_age_min:.0f} menit | log age: {log_age_min:.1f} menit")
print("engine hidup" if log_age_min < 90 else "engine MATI/log beku")
