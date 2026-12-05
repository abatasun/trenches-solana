# -*- coding: utf-8 -*-
"""_probe_k217_findpid.py — cari python engine SOL via cwd (cmdline terkunci)."""
import psutil

hits = []
for p in psutil.process_iter(["pid", "name", "create_time", "cwd"]):
    try:
        if "python" not in (p.info["name"] or "").lower():
            continue
        cwd = ""
        try:
            cwd = p.info["cwd"] or p.cwd()
        except Exception:
            try:
                cwd = p.cwd()
            except Exception:
                cwd = "?"
        if cwd and "trenches-solana" in str(cwd).replace("\\", "/").lower():
            hits.append((p.info["pid"], str(cwd), p.info["create_time"]))
    except Exception:
        continue

print("engine SOL pids (via cwd):")
for pid, cwd, ct in hits:
    print(" ", pid, "|", cwd)
if not hits:
    print("  TIDAK ADA")
