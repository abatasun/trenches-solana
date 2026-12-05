# -*- coding: utf-8 -*-
"""[K232] Kill engine SOL lama (proses elevated, cmdline kosong) — cari via
start-time dgn exe venv + cwd locks. Terima PID dari argumen CLI."""
import os
import sys
import io
import time

import psutil

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                              errors="replace")
TARGETS = [int(x) for x in sys.argv[1:]] or [9980, 21656]
for pid in TARGETS:
    try:
        p = psutil.Process(pid)
        print(f"kill {pid} ({p.name()}) ...")
        p.kill()
    except psutil.NoSuchProcess:
        print(f"{pid} sudah mati")
    except Exception as e:
        print(f"{pid} gagal: {e}")
time.sleep(2)
for pid in TARGETS:
    print(pid, "masih hidup" if psutil.pid_exists(pid) else "mati")
