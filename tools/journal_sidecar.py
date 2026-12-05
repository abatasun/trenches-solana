"""journal_sidecar.py — loader sidecar koreksi jurnal (OTORITATIF).

Sumber: logs/regime_journal_corrections.csv (ditulis engine; 1 baris = 1 SELL
yang angka as-written-nya salah, mis. unit feed junk / phantom).

Konsumen (digest, ablation, forward, dashboard, health) memakai modul ini supaya
angka yang dilaporkan = usd_real, bukan as-written. Fail-safe: file hilang/broken
-> {} (no-op, angka tetap as-written) supaya tak pernah mematikan kanal.

Kunci pencocokan: (ts SELL:int, token[:16].lower()).
"""
from __future__ import annotations

import csv
import os

CORR_DEFAULT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "logs", "regime_journal_corrections.csv")

_cache: dict = {"mtime": None, "path": None, "map": {}}


def load_corrections(path: str = CORR_DEFAULT) -> dict:
    """{(ts:int, token16:str) -> usd_real:float}. mtime-cached, fail-safe {}."""
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return {}
    if _cache["mtime"] == mt and _cache["path"] == path:
        return _cache["map"]
    m: dict = {}
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                try:
                    key = (int(float(r["ts"])), str(r.get("token") or "")[:16].lower())
                    m[key] = float(r.get("usd_real") or 0.0)
                except (KeyError, TypeError, ValueError):
                    continue
    except OSError:
        m = {}
    _cache.update(mtime=mt, path=path, map=m)
    return m


def usd_real(corr: dict, ts, token, usd_as_written) -> float:
    """usd terkoreksi bila (ts, token[:16]) ada di sidecar; selain itu as-written."""
    try:
        cu = corr.get((int(ts), str(token)[:16].lower()))
    except (TypeError, ValueError):
        return float(usd_as_written or 0.0)
    if cu is None:
        return float(usd_as_written or 0.0)
    return cu


def is_corrected(corr: dict, ts, token) -> bool:
    try:
        return (int(ts), str(token)[:16].lower()) in corr
    except (TypeError, ValueError):
        return False
