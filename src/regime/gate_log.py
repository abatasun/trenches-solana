"""[C 07/10] Log keputusan gate basis ENTRY (K97) — file TERPISAH, header sendiri.

Alasan terpisah: diag exit (25→29 kolom) tak perlu migrasi lagi; gate ini artefak
baru dgn skema sendiri. Read-only bagi alat kesehatan data.

Flag `enforced`: 0 = mode SHADOW (entry tetap jalan, keputusan hanya dicatat),
1 = mode ENFORCE (entry diblok saat verdict STALE_BASIS/OFF_MARKET).
"""
from __future__ import annotations

import csv
import os
import time
from datetime import datetime, timedelta, timezone

WIB = timezone(timedelta(hours=7))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, "logs", "regime_entry_gate.csv")

COLS = ["ts_wib", "token16", "sym", "regime", "bar_ts_wib", "entry_px", "mkt_px",
        "dev_pct", "verdict", "bot_pool", "pool_seen", "pool_hit", "liq_usd",
        "bar_src", "enforced", "note"]


def _num(v, nd: int = 10):
    try:
        if v is None or v == "":
            return ""
        return round(float(v), nd)
    except Exception:
        return ""


def _wib(ts) -> str:
    try:
        ts = float(ts or 0)
    except Exception:
        return ""
    if ts <= 0:
        return ""
    return datetime.fromtimestamp(ts, WIB).strftime("%Y-%m-%d %H:%M:%S")


def log_gate(*, st, regime: str, verdict: str, dev_pct, bar_ts, entry_px, mkt_px,
             bot_pool: str = "", pool_seen: str = "", pool_hit=0, liq_usd=None,
             enforced: bool = False, note: str = "") -> None:
    """Tulis 1 baris keputusan gate. TIDAK pernah raise (anti-crash seperti exit_diag)."""
    try:
        row = {
            "ts_wib": _wib(time.time()),
            "token16": (getattr(st, "token", "") or "")[:16],
            "sym": getattr(st, "symbol", "") or "",
            "regime": regime or "",
            "bar_ts_wib": _wib(bar_ts),
            "entry_px": _num(entry_px), "mkt_px": _num(mkt_px),
            "dev_pct": _num(dev_pct, 2), "verdict": verdict or "",
            "bot_pool": (bot_pool or "")[:42], "pool_seen": (pool_seen or "")[:42],
            "pool_hit": pool_hit, "liq_usd": _num(liq_usd, 2),
            "bar_src": getattr(st, "bar_src", "") or "",
            "enforced": 1 if enforced else 0,
            "note": (note or "")[:160],
        }
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        new = (not os.path.exists(OUT)) or os.path.getsize(OUT) == 0
        with open(OUT, "a", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=COLS)
            if new:
                w.writeheader()
            w.writerow(row)
    except Exception:
        pass
