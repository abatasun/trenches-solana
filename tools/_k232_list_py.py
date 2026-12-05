# -*- coding: utf-8 -*-
"""K232 restart v2: cwd psutil mungkin None utk proses elevated — pakai
open_files + environ + name python.exe semua, cek satu-satu."""
import psutil, sys, io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
cands = []
for p in psutil.process_iter(["pid", "name", "cmdline", "create_time"]):
    try:
        nm = (p.info["name"] or "").lower()
        if "python" not in nm:
            continue
        cl = " ".join(p.info["cmdline"] or [])
        cands.append((p.pid, cl[:110]))
    except Exception:
        continue
for pid, cl in cands:
    print(pid, "::", cl)
