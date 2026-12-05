# -*- coding: utf-8 -*-
"""exit_context.py — K210 (30/11): snapshot 5 indikator exit-artikel pada
SETIAP posisi open (Fase-1 plan operator: "log-only exit_ctx event dgn 5
indikator artikel di setiap posisi open — kumpulkan data counterfactual
otomatis"). Log-only, NOL gate, NOL sentuh path exit.

DATA (nol API baru — semua field sudah dihitung engine):
  1. mfe_pct            — pos.mfe_pct (sudah dilacak per posisi)
  2. vol_ratio          — ctx["vol_ratio"] (vol 3 bar vs 6 bar sebelumnya)
  3. mcap_usd / liq     — st.mcap_usd / st.liquidity_usd (refresh per cycle)
  4. holders + Δ3-titik — st.holders_history (SUMBER SAMA dgn gate fomo yang
     di-MATIKAN K209 karena stale — umur snapshot tak tersedia → bar_age_min
     dicatat sebagai proksi freshness, pelajaran K209)
  5. up2                — dua close naik berturut (proksi absorb/reversi,
     HIPOTESIS log-only, bukan gate)

KONTRAK jsonl (logs/regime_exit_context.jsonl): event "open" per BUY sukses.
Pairing dgn outcome dilakukan DI ATAS journal saat analisis (baris SELL di
regime_journal.csv sudah membawa kondisi exit: holders_at_exit, liq_ratio,
vol_ratio) — modul ini TIDAK mengubah schema jurnal.

Fail-open: tak pernah raise. Rollback: exit_context_enabled=False + restart
(1 flag). NOL efek keputusan (shadow murni).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_exit_context.jsonl"


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def _write(row: dict) -> None:
    try:
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, separators=(",", ":")) + "\n")
    except Exception:
        pass


def observe_open(cfg, st, pos, token16: str, symbol: str, regime: str,
                 vol_ratio=None, lower_highs=None) -> None:
    """Snapshot 5 indikator exit pada posisi open. Log-only, fail-open."""
    try:
        if not getattr(cfg, "exit_context_enabled", False):
            return
        if pos is None:
            return
        now = time.time()
        bars = getattr(st, "bars_4h", None) or []
        last_close = _f(bars[-1][4]) if len(bars) >= 1 else None
        prev_close = _f(bars[-2][4]) if len(bars) >= 2 else None
        prev2_close = _f(bars[-3][4]) if len(bars) >= 3 else None
        hh = getattr(st, "holders_history", None) or []
        holders = _f(hh[-1]) if hh else None
        h_delta = _f(hh[-1] - hh[-3]) if len(hh) >= 3 else None
        bar_ts = _f(bars[-1][0]) if bars else None
        row = {
            "ts": now,
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "event": "open",
            "token16": token16,
            "symbol": symbol,
            "regime": regime,
            "entry_px": _f(getattr(pos, "price", None)),
            "entry_usd": _f(getattr(pos, "entry_usd", None)),
            "bars_held": getattr(pos, "bars", None),
            "mfe_pct": _f(getattr(pos, "mfe_pct", None)),
            "vol_ratio": _f(vol_ratio),
            "mcap_usd": _f(getattr(st, "mcap_usd", None)),
            "liq_usd": _f(getattr(st, "liquidity_usd", None)),
            "holders": holders,
            "holders_delta3": h_delta,
            "lower_highs": lower_highs,
            "bar_age_min": (round((now - bar_ts) / 60.0, 1) if bar_ts else None),
            "up2": bool(last_close and prev_close and prev2_close
                        and last_close > prev_close > prev2_close),
        }
        _write(row)
    except Exception:
        pass
