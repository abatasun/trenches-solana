# -*- coding: utf-8 -*-
"""shadow_exit_overlay.py — K169/K170 (11/11): overlay exit alternatif lane D.
LOG-ONLY, NOL GATE (pola shadow_microtp.py K167 / shadow_exit.py K131).

Latar (studi 11/11, jurnal 30 hari lane D_MIGRATED, n=53 SELL):
  * TRAIL n=44 (83%), med outcome -2,3%, med MFE 8,8% — trail 10% IKUT TURUN
    dari peak rendah: posisi untung tipis terpotong, posisi lahir-merah
    digotong sampai -10..-20%.
  * Lahir-merah (MFE<2%) n=16, med -10,7%, sum -171pp.
PENTING (desain): NOMFE live K134 (nomfe_live_enabled=True) sudah exit
posisi bars>=2 & MFE<10% di harga pasar — jadi overlay ini BUKAN "level
statis naif": setiap kandidat exit dibandingkan dengan exit nyata yang
sudah/sedang berjalan (counterfactual):

  * K169 lahir-merah: posisi D dengan bars>=2 & MFE<2% dianggap "lahir-merah";
    overlay mengukur fill hipotetis -5% (cap) vs outcome exit nyata saat
    posisi benar-benar tertutup. Baris status per tick + pasangan close.
  * K170 trail-floor: trail_effective D = max(trail_pct, 3%) DAN floor
    exit = entry_px*0,97 bila posisi PERNAH hijau (peak >= entry*(1+2%)).
    Posisi belum pernah hijau TIDAK dapat floor (mencegah menggondol lahir-
    merah lebih lama). Overlay menandai tick di mana jalur nyata sudah
    memicu exit tapi floor masih menahan (hold), utk dihitung delta-nya.

Kontrak keselamatan (sama dgn shadow lain):
  * TIDAK mengubah keputusan trading — hanya append
    logs/regime_shadow_exit_overlay.jsonl.
  * Fail-open: semua error ditelan (return None / False).
  * Rollback: config.shadow_overlay_d_enabled=False + restart (1 flag).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_exit_overlay.jsonl"

# state in-memory: token16 -> dict (dilindungi _SEEN_MAX anti bocor)
_SEEN: dict = {}
_SEEN_MAX = 4096

# floor trail minimum (K170): trail efektif tidak boleh lebih rapat dari ini
TRAIL_FLOOR_PCT = 3.0
# had-gain minimal utk floor BEP (K170): posisi wajib pernah hijau >= ini
GREEN_GATE_PCT = 2.0
# K169: ambang lahir-merah (MFE) & cap exit
REDBIRTH_MFE_PCT = 2.0
REDBIRTH_CAP_PCT = -5.0


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def reset() -> None:
    """Reset dedupe/state (dipakai test)."""
    _SEEN.clear()


def _write(row: dict) -> None:
    try:
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=True) + "\n")
    except Exception:
        pass


def _rec(token16: str):
    if len(_SEEN) > _SEEN_MAX:
        _SEEN.clear()
    return _SEEN.setdefault(token16, {})


def overlay_trail_pct(trail_pct, had_green: bool) -> float | None:
    """K170: trail efektif overlay utk posisi D.

    = max(trail_pct, TRAIL_FLOOR_PCT); floor BEP (3%) hanya utk posisi
    pernah hijau (peak >= entry*(1+GREEN_GATE_PCT/100)). Posisi lahir-merah
    TIDAK dapat floor (overlay tetap pakai trail apa adanya) — mencegah
    menggondol lahir-merah lebih lama. Return None bila input tak valid.
    """
    try:
        t = _f(trail_pct)
        if t is None or t <= 0:
            return None
        t = t * 100.0 if t < 1.0 else t  # terima 0.10 maupun 10.0
        eff = max(t, TRAIL_FLOOR_PCT) if had_green else t
        return eff
    except Exception:
        return None


def had_green(peak_px, entry_px) -> bool:
    """True bila posisi pernah hijau >= GREEN_GATE_PCT dari entry."""
    p, e = _f(peak_px), _f(entry_px)
    if not p or not e or e <= 0:
        return False
    return (p / e - 1.0) * 100.0 >= GREEN_GATE_PCT


def observe_tick(cfg, token16: str, symbol: str, regime: str,
                 live_px, entry_px, trail_pct=None, peak_px=None,
                 bars=None, mfe_pct=None, ts: float | None = None) -> dict | None:
    """Evaluasi overlay K169/K170 utk 1 posisi D pada 1 tick live (~90s).

    Return dict status overlay (None bila tak relevan). Tulis baris jsonl
    saat kandidat AKTIF:
      * status "redbirth"  (K169): bars>=2 & MFE<2% → cap -5% dipantau.
      * status "floor_hold" (K170): jalur nyata sudah trigger exit live
        (live_px <= peak*(1-trail)) tapi floor entry*0,97 masih di bawah
        harga → hold hipotetis (posisi pernah hijau saja).
    Dedupe per status per posisi (1 baris per status, bukan spam per tick).
    """
    try:
        if not getattr(cfg, "shadow_overlay_d_enabled", False):
            return None
        if "D_MIGRATED" not in str(regime or ""):
            return None
        px = _f(live_px)
        ep = _f(entry_px)
        if not px or not ep or ep <= 0:
            return None
        now = float(ts if ts is not None else time.time())
        rec = _rec(str(token16))
        # --- K169: lahir-merah ---
        st169 = None
        nb = _f(bars)
        mf = _f(mfe_pct)
        if nb is not None and nb >= 2 and mf is not None and mf < REDBIRTH_MFE_PCT:
            st169 = "redbirth"
        # --- K170: floor-hold (posisi pernah hijau) ---
        st170 = None
        tr = _f(trail_pct)
        pk = _f(peak_px)
        if tr is not None and tr > 0 and pk is not None and pk > 0:
            tr_pct = tr * 100.0 if tr < 1.0 else tr
            if had_green(pk, ep) and px <= pk * (1.0 - max(tr_pct, TRAIL_FLOOR_PCT) / 100.0):
                floor_px = ep * 0.97  # K170: floor exit = entry*0,97
                if px > floor_px:
                    st170 = "floor_hold"
                    rec["hold_px"] = rec.get("hold_px") or px  # px saat hold dimulai
        if st169 is None and st170 is None:
            return None
        ev = []
        if st169 and rec.get(st169) is not True:
            rec[st169] = True
            ev.append(st169)
        if st170 and rec.get(st170) is not True:
            rec[st170] = True
            ev.append(st170)
        if not ev:
            return None  # sudah pernah dilaporkan — dedupe
        for status in ev:
            row = {
                "ts": round(now, 1),
                "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
                "event": "tick",
                "status": status,
                "token16": str(token16),
                "symbol": str(symbol or ""),
                "regime": str(regime or ""),
                "live_px": px,
                "entry_px": ep,
                "trail_pct": _f(tr),
                "peak_px": _f(pk),
                "bars": _f(nb),
                "mfe_pct": _f(mf),
                "redbirth_cap_pct": REDBIRTH_CAP_PCT if st169 else None,
                "floor_px": round(ep * 0.97, 12) if st170 else None,
            }
            _write(row)
        return {"status": ev}
    except Exception:
        return None


def observe_close(cfg, token16: str, symbol: str, regime: str,
                  exit_reason: str = "", outcome_pct=None, usd=None,
                  mfe_pct=None, ts: float | None = None) -> bool:
    """Pasangkan outcome exit NYATA dgn status overlay yang pernah aktif.

    Baris "close" membawa delta counterfactual per status yang aktif:
      * redbirth  → delta = outcome_nyata - (-5%)  (negatif = cap lebih baik).
      * floor_hold → delta = outcome_nyata - hold_hipotetis saat hold dimulai
        (disimpan saat tick; negatif = hold lebih baik).
    Return True bila baris close ditulis. Aman: tak pernah raise.
    """
    try:
        if not getattr(cfg, "shadow_overlay_d_enabled", False):
            return False
        tok = str(token16)
        rec = _SEEN.pop(tok, None)
        if not rec:
            return False
        now = float(ts if ts is not None else time.time())
        row = {
            "ts": round(now, 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "event": "close",
            "token16": tok,
            "symbol": str(symbol or ""),
            "regime": str(regime or ""),
            "exit_reason": str(exit_reason or "")[:80],
            "outcome_pct": _f(outcome_pct),
            "usd": _f(usd),
            "mfe_pct": _f(mfe_pct),
            "redbirth": bool(rec.get("redbirth")),
            "floor_hold": bool(rec.get("floor_hold")),
            "hold_px": rec.get("hold_px"),
        }
        _write(row)
        return True
    except Exception:
        return False
