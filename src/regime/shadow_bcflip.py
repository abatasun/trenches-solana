# -*- coding: utf-8 -*-
"""SHADOW-BCFLIP (K157, 09/11) — simulasi flip B<->C terhadap dump global.

Hipotesis operator: dump global -> buka C & tutup B; pump global -> tutup C & buka B.
Shadow ini mengukur counterfactual-nya TANPA mengubah trading:

  * Saat dump (mcap_24h_pct < dump_pct): kandidat B yang SINYAL READY (lolos semua
    gate sebelum dump) dicatat sbg "would-enter-B-saat-dump" — diblok secara
    HIPOTESIS saja (log-only).
  * Saat pasar OK (mcap >= dump_pct): kandidat C yang sinyal READY dicatat sbg
    "would-enter-C-saat-pump" — diblok secara HIPOTESIS (log-only).
  * Sisi berlawanan (B saat pasar OK / C saat dump) sudah nyata di live + K148.

Baris yang ditulis ke logs/regime_shadow_bcflip.jsonl:
  ts, iso, token16, symbol, regime, side ("B-dump"|"C-ok"), mcap_24h_pct,
  dump_pct, entry_px, vr, mcap_usd, liq_usd, msg
Outcome diukur terpisah oleh tools/shadow_blocked_report.py (extend sumber).

Kontrak keselamatan (pola shadow_mkt_blocked / shadow_bvr_blocked):
  * TIDAK mengubah keputusan trading — hanya append JSON. Fail-open total.
  * Dedupe 1 baris per (token16, jam, side).
  * Rollback: config.shadow_bcflip_enabled=False + restart (1 flag).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_bcflip.jsonl"

SEEN: set = set()
SEEN_MAX = 4096


def observe_flip(cfg, st, token16: str, symbol: str, regime: str, side: str,
                 mcap_24h_pct, dump_pct: float, ev_price=None,
                 vr=None, msg: str = "", ts: float | None = None) -> dict | None:
    """Catat kandidat hipotesis-flip (B saat dump / C saat pasar OK). Fail-open."""
    try:
        if not getattr(cfg, "shadow_bcflip_enabled", False):
            return None
        now = float(ts if ts is not None else time.time())
        k = (str(token16), round(now // 3600, 0), str(side))
        if k in SEEN:
            return None
        SEEN.add(k)
        if len(SEEN) > SEEN_MAX:
            SEEN.clear()
        row = {
            "ts": now,
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "token16": str(token16),
            "symbol": str(symbol),
            "regime": str(regime),
            "side": str(side),
            "mcap_24h_pct": round(float(mcap_24h_pct), 2) if mcap_24h_pct is not None else None,
            "dump_pct": float(dump_pct),
            "entry_px": float(ev_price) if ev_price else None,
            "vr": (round(float(vr), 2) if vr else None),
            "mcap_usd": float(getattr(st, "mcap_usd", 0) or 0) or None,
            "liq_usd": float(getattr(st, "liquidity_usd", 0) or 0) or None,
            "msg": str(msg)[:200],
        }
        PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, separators=(",", ":")) + "\n")
        return row
    except Exception:
        return None  # fail-open: shadow tak boleh ganggu trading
