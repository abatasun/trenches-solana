# -*- coding: utf-8 -*-
"""SHADOW-DOWNTREND (K172-regime, 12/11) — skor downtrend 0-3 per token universe.
LOG-ONLY, NOL GATE — pola shadow_exit (13/10) / shadow_floor_alt (K147).

Tujuan: ukur FORWARD apakah skor downtrend tinggi saat ENTRY (=kandidat masuk
fase distribusi) berkorelasi dgn outcome posisi buruk. Kalau terbukti OOS,
promosi kandidat: filter entry atau flag regime. TANPA data ini (sensor
data oleh gate), hipotesis tak pernah bisa diuji.

Skor 0-3 (semua dari TokenState — tanpa panggilan API tambahan):
  1. struktur: 3 bar 4h terakhir close menurun (lower-low sederhana)
  2. retrace: |retrace_from_peak_48h| >= 30% (zona distribusi C)
  3. demand: holders tidak rising (terbukti >=3 titik) DAN volume tidak expanding
DIST sementara = skor >= 2 (anotasi jsonl saja; engine tak membaca verdict).

Kontrak keselamatan (sama dgn shadow_exit.py):
  * TIDAK mengubah keputusan trading — hanya append JSONL ke
    logs/regime_shadow_downtrend.jsonl. Tak menyentuh state/jurnal/posisi.
  * Fail-open: semua error ditelan (return None).
  * Rollback: cfg.shadow_downtrend_enabled=False + restart (1 flag).

Baris JSONL event=SCORE: ts, iso, token16, symbol, regime (BARU, pasca-classify),
  score, s_struct, s_retrace, s_demand, retrace_pct, holders_n, price.
Analisis: join dengan jurnal exit (outcome_pct) — butuh n>=30 + OOS split-waktu
sebelum promosi (aturan fleet).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_downtrend.jsonl"

RETRACE_TH = 30.0   # % retrace dari peak 48h = zona distribusi (selaras K124)


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def _iso(ts: float) -> str:
    return time.strftime("%d/%m %H:%M:%S", time.localtime(ts))


def downtrend_score(st) -> dict:
    """Skor 0-3 pure dari TokenState. Return dict komponen (tanpa efek samping)."""
    out = {"score": 0, "s_struct": 0, "s_retrace": 0, "s_demand": 0,
           "retrace_pct": None, "holders_n": 0}
    bars = getattr(st, "bars_4h", None) or []
    # 1. struktur: 3 close terakhir menurun berurutan
    if len(bars) >= 3:
        c3 = [bars[-3][4], bars[-2][4], bars[-1][4]]
        if c3[0] > c3[1] > c3[2]:
            out["s_struct"] = 1
    # 2. retrace dari peak 48h
    retr = st.retrace_from_peak_pct()
    out["retrace_pct"] = retr
    if retr is not None and abs(retr) >= RETRACE_TH:
        out["s_retrace"] = 1
    # 3. demand mati: holders tak terbukti naik + volume tak expanding
    hs = [x for x in (getattr(st, "holders_history", None) or []) if x and x > 0]
    out["holders_n"] = len(hs)
    if len(hs) >= 3 and not st.holders_rising() and not st.vol_expanding():
        out["s_demand"] = 1
    out["score"] = out["s_struct"] + out["s_retrace"] + out["s_demand"]
    return out


def observe(cfg, st, token16: str, symbol: str, regime: str,
            ts: float | None = None):
    """Append satu baris SCORE. LOG-ONLY, fail-open, tanpa dedupe-state
    (tiap siklus baris baru — analisis pakai ts). Return baris atau None."""
    try:
        if not getattr(cfg, "shadow_downtrend_enabled", False):
            return None
        d = downtrend_score(st)
        now = float(ts if ts is not None else time.time())
        price = None
        bars = getattr(st, "bars_4h", None) or []
        if bars:
            price = _f(bars[-1][4])
        row = {
            "event": "SCORE",
            "ts": round(now, 3),
            "iso": _iso(now),
            "token16": str(token16),
            "symbol": str(symbol)[:16],
            "regime": str(regime),
            "score": d["score"],
            "s_struct": d["s_struct"],
            "s_retrace": d["s_retrace"],
            "s_demand": d["s_demand"],
            "retrace_pct": (round(d["retrace_pct"], 2)
                            if d["retrace_pct"] is not None else None),
            "holders_n": d["holders_n"],
            "price": price,
        }
        PATH.parent.mkdir(parents=True, exist_ok=True)
        with PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row
    except Exception:
        return None  # fail-open
