# -*- coding: utf-8 -*-
"""_k167_census.py — bedah proses regime_live: parent, create_time, cmd."""
import datetime as dt
import psutil

targets = []
for p in psutil.process_iter(["pid", "ppid", "cmdline", "create_time", "name"]):
    try:
        cl = " ".join(p.info["cmdline"] or [])
        if "regime_live" in cl or ("cmd.exe" in (p.info["name"] or "").lower() and "RUN_REGIME" in cl):
            targets.append(p)
    except Exception:
        pass

for p in targets:
    try:
        ct = dt.datetime.fromtimestamp(p.info["create_time"]).strftime("%H:%M:%S")
        parent = psutil.Process(p.info["ppid"])
        pcl = " ".join(parent.cmdline() or [])[:80]
        print(f"pid={p.info['pid']} start={ct} name={p.info['name']}")
        print(f"   cmd: {' '.join(p.info['cmdline'] or [])[:100]}")
        print(f"   parent={p.info['ppid']} [{pcl}]")
    except Exception as e:
        print(p.info["pid"], "ERR", e)
