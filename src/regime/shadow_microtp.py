# -*- coding: utf-8 -*-
"""shadow_microtp.py — K167 (11/11): deteksi momen kecil (micro-TP) di jalur live.
LOG-ONLY, NOL GATE (pola shadow_ind_entry.py K139 / shadow_vr_entry.py K137).

Latar (studi 11/11, jurnal 30 hari): 246/427 trade (58%) sempat menyentuh
MFE >= +2% lalu close NEGATIF — momen kecil hilang karena exit dominan jalur
bar 4h (median -11%). Operator target: tangkap momen kecil konsisten, 1%/hari
sudah bagus. Instrumen ini mengukur forward: berapa kali +2% tersentuh, berapa
lama tercapai, dan apa outcome finalnya → bahan A/B counterfactual n>=30
sebelum ladder micro-TP (jual sebagian kecil lot di +2%) dipertimbangkan.

Isi: saat harga live (jalur K85, interval ~90s) menyentuh
entry_px * (1 + threshold_pct/100) → tulis 1 baris per posisi (dedupe
per posisi). Outcome final dilengkapi kemudian oleh observe_close() saat
posisi SELL (pairing in-memory + fallback scan file).

Kontrak keselamatan (sama dgn shadow lain):
  * TIDAK mengubah keputusan trading — hanya append logs/regime_shadow_microtp.jsonl.
  * Fail-open: semua error ditelan (return None / False).
  * Rollback: config.shadow_microtp_enabled=False + restart (1 flag).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_microtp.jsonl"

# state in-memory: token16 -> dict proses mikro-TP berjalan
_SEEN: dict = {}
_SEEN_MAX = 4096


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def reset() -> None:
    """Reset dedupe state (dipakai test)."""
    _SEEN.clear()


def observe_tick(cfg, token16: str, symbol: str, regime: str,
                 live_px, entry_px, ts: float | None = None,
                 threshold_pct: float = 2.0) -> bool:
    """Cek harga live satu posisi; tulis 1 baris saat level mikro tersentuh.

    Return True bila baris ditulis (atau sudah pernah — posisi tracked),
    False bila tidak relevan/error. Aman: tak pernah raise.
    """
    try:
        if not getattr(cfg, "shadow_microtp_enabled", False):
            return False
        px = _f(live_px)
        ep = _f(entry_px)
        if not px or not ep or ep <= 0:
            return False
        tok = str(token16)
        now = float(ts if ts is not None else time.time())
        rec = _SEEN.get(tok)
        if rec is not None:
            return True  # sudah tracked — jangan tulis lagi (dedupe per posisi)
        thr = float(getattr(cfg, "shadow_microtp_threshold_pct", threshold_pct) or threshold_pct)
        level = ep * (1.0 + thr / 100.0)
        if px < level:
            return False  # belum tersentuh
        # pertama kali tersentuh → tulis baris
        if len(_SEEN) > _SEEN_MAX:
            _SEEN.clear()
        rec = {
            "hit_ts": round(now, 1),
            "entry_px": ep,
            "level_px": round(level, 12),
        }
        _SEEN[tok] = rec
        row = {
            "ts": round(now, 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "token16": tok,
            "symbol": str(symbol or ""),
            "regime": str(regime or ""),
            "threshold_pct": thr,
            "entry_px": ep,
            "live_px": px,
            "level_px": round(level, 12),
            "gain_at_hit_pct": round((px / ep - 1.0) * 100.0, 2),
        }
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=True) + "\n")
        return True
    except Exception:
        return False


def observe_close(cfg, token16: str, symbol: str, regime: str,
                  exit_reason: str = "", outcome_pct=None,
                  usd=None, mfe_pct=None, ts: float | None = None) -> bool:
    """Lengkapi baris mikro-TP dgn outcome final saat posisi SELL.

    Tulis baris kedua (event="close") yang memasangkan outcome final ke
    hit sebelumnya. Return True bila baris close ditulis. Aman: tak pernah raise.
    """
    try:
        if not getattr(cfg, "shadow_microtp_enabled", False):
            return False
        tok = str(token16)
        rec = _SEEN.pop(tok, None)
        if rec is None:
            return False  # tidak pernah menyentuh level → nol baris
        now = float(ts if ts is not None else time.time())
        row = {
            "ts": round(now, 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "event": "close",
            "token16": tok,
            "symbol": str(symbol or ""),
            "regime": str(regime or ""),
            "hit_ts": rec.get("hit_ts"),
            "entry_px": rec.get("entry_px"),
            "level_px": rec.get("level_px"),
            "exit_reason": str(exit_reason or ""),
            "outcome_pct": _f(outcome_pct),
            "usd": _f(usd),
            "mfe_pct": _f(mfe_pct),
        }
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=True) + "\n")
        return True
    except Exception:
        return False
