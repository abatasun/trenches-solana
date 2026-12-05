# -*- coding: utf-8 -*-
"""shadow_tp_sl_lane_c.py — K204 (28/11): bayangan TP hard +10% / SL hard -15%
khusus lane C_POSTPUMP (dipasang menindak rekomendasi bedah anatomi loss 28/11).

LATAR (jurnal C_POSTPUMP n=329, 01/09-04/11, Σ ≈ -$14.050 = 73% total rugi
engine):
  * NEVER-WENT: trade yang tak pernah naik (MFE<5%) n=66, WR 2%, PF 0,00,
    avg -32% — SL hard -15% membatasi luka ini dari -32% ke -15%.
  * GIVE-BACK: 195/274 trade pernah MFE>=+10% tapi 122 di antaranya tutup
    di bawah +10% (give-back ±4.000pp) — TP hard +10% mengunci gain ini.
  * SIMULASI (split 15/10): TRAIN PF 0,75->1,59 (Σ -1265->+813pp);
    OOS PF 0,65->0,82 (Σ -50->-25pp). OOS tetap minus = ini UJI FORWARD,
    bukan vonis; edge belum terbukti.

CATATAN HONEST-PATH (sama dgn K193): tanpa path intra-interval, replay
historis haram. Counterfactual di sini = keputusan TIAP TICK:
  * SL  : bila live_px <= entry_px*(1-15%) -> would-SL terpicu (fill=level SL).
  * TP  : bila live_px >= entry_px*1.10 -> would-TP terpicu (fill=level TP).
  * WOULD-TP yang TAK terpicu dikatakan tidak menyentuh level TP pada tick
    itu (bukan klaim path penuh) — analisis n & median, bukan klaim per-kasus.
  * NOMFE live K134 & trailing K85 tetap jalur exit NYATA (modul ini
    log-only, nol gate).

Kontrak jsonl (logs/regime_shadow_tpsl_c.jsonl):
  * event "tick"  : status per tick arming (dedupe per fase per posisi).
  * event "close" : pasangan outcome exit NYATA + delta counterfactual
    (cf_delta_pp = would - actual, bila keduanya terukur).
  * Fail-open: tak pernah raise. Rollback: shadow_tpsl_c_enabled=False
    + restart (1 flag). NOL efek keputusan.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_tpsl_c.jsonl"

TP_PCT = 10.0   # would-TP hard: live_px >= entry*1.10
SL_PCT = 15.0   # would-SL hard: live_px <= entry*0.85

# state in-memory: token16 -> dict(entry_px, fired: {tp:bool, sl:bool})
_SEEN: dict = {}
_SEEN_MAX = 4096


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


def observe_tick(cfg, token16: str, symbol: str, regime: str,
                 live_px, entry_px, bars=None, mfe_pct=None,
                 ts: float | None = None) -> dict | None:
    """Keputusan counterfactual TP/SL hard utk 1 posisi C_POSTPUMP per tick.

    Return dict status / None bila tak relevan. Log-only, fail-open.
    """
    try:
        if not getattr(cfg, "shadow_tpsl_c_enabled", False):
            return None
        if "C_POSTPUMP" not in str(regime or ""):
            return None
        ep = _f(entry_px)
        lp = _f(live_px)
        if not ep or ep <= 0 or not lp or lp <= 0:
            return None
        tok = str(token16)
        rec = _SEEN.get(tok)
        if rec is None or rec.get("entry_px") != ep:
            if len(_SEEN) >= _SEEN_MAX:
                _SEEN.clear()
            rec = _SEEN[tok] = {"entry_px": ep, "fired": {}}
        now = float(ts if ts is not None else time.time())
        status = None
        tp_lvl = ep * (1.0 + TP_PCT / 100.0)
        sl_lvl = ep * (1.0 - SL_PCT / 100.0)
        if lp >= tp_lvl and not rec["fired"].get("tp"):
            rec["fired"]["tp"] = True
            status = "would_tp"
        elif lp <= sl_lvl and not rec["fired"].get("sl"):
            rec["fired"]["sl"] = True
            status = "would_sl"
        if status:
            row = {
                "ts": round(now, 1),
                "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
                "event": "tick",
                "status": status,
                "token16": tok,
                "symbol": str(symbol or ""),
                "regime": str(regime or ""),
                "entry_px": ep,
                "live_px": lp,
                "tp_level": round(tp_lvl, 10),
                "sl_level": round(sl_lvl, 10),
                "bars": _f(bars),
                "mfe_pct": _f(mfe_pct),
                "tp_pct": TP_PCT,
                "sl_pct": SL_PCT,
            }
            _write(row)
            return {"status": status}
        return None
    except Exception:
        return None


def observe_close(cfg, token16: str, symbol: str, regime: str,
                  exit_reason: str = "", outcome_pct=None, usd=None,
                  mfe_pct=None, ts: float | None = None) -> bool:
    """Pasangkan outcome exit NYATA dgn keputusan would-TP/SL yang pernah aktif.

    delta counterfactual: would exit di level (±10/∓15 dilihat dari ENTRY),
    actual = outcome nyata. cf_delta_pp = would - actual (>0 = TP/SL lebih
    baik). Bila dua fase sama-sama terpicu, dipakai yang pertama (urut ts).
    Return True bila baris close ditulis. Aman: tak pernah raise.
    """
    try:
        if not getattr(cfg, "shadow_tpsl_c_enabled", False):
            return False
        tok = str(token16)
        rec = _SEEN.pop(tok, None)
        if not rec:
            return False
        out = _f(outcome_pct)
        usd_v = _f(usd)
        ep = rec.get("entry_px")
        first = None
        fired = rec.get("fired") or {}
        if fired.get("tp"):
            first = "would_tp"
        elif fired.get("sl"):
            first = "would_sl"
        if first and ep and out is not None:
            would = TP_PCT if first == "would_tp" else -SL_PCT
            cf_delta = round(would - out, 2)
        else:
            would = None
            cf_delta = None
        row = {
            "ts": round(float(ts if ts is not None else time.time()), 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(
                float(ts if ts is not None else time.time()))),
            "event": "close",
            "token16": tok,
            "symbol": str(symbol or ""),
            "regime": str(regime or ""),
            "exit_reason": str(exit_reason or "")[:80],
            "outcome_pct": out,
            "usd": usd_v,
            "mfe_pct": _f(mfe_pct),
            "entry_px": ep,
            "would_first": first,
            "would_pct": would,
            "cf_delta_pp": cf_delta,
        }
        _write(row)
        return True
    except Exception:
        return None


def report() -> dict:
    """Ringkasan state (utk alat laporan/manual)."""
    fired_tp = sum(1 for r in _SEEN.values() if (r.get("fired") or {}).get("tp"))
    fired_sl = sum(1 for r in _SEEN.values() if (r.get("fired") or {}).get("sl"))
    return {"tracked": len(_SEEN), "fired_tp": fired_tp, "fired_sl": fired_sl}
