# -*- coding: utf-8 -*-
"""SHADOW-CDIST-BLOCKED (K145, 04/11) — bayangan gate distribusi C (bab 13 Type-2).
LOG-ONLY, NOL GATE (pola shadow_bvr_blocked.py K144 & shadow_vr_entry.py K137).

Latar (bedah 04/11, permintaan operator):
  * Gate distribusi C = penghambat terbesar lane C: Sep 8.995 blok vs 325 BUY
    (97%), Okt 2.786 vs 21 (99%), Nov 142 vs 0 (100%). Latch permanen
    (lower_high_count >= 2 → distribution_blocked, reset hanya bila high baru).
  * Counterfactual historis MUSTAHIL: 0/105 token terblok 20/10..04/11 masih
    punya kline di cache (survivorship, window 100 bar) dan tak ada state file.
  * Vonis threshold lh (2? 3? latch vs expire?) menunggu data FORWARD:
    catat tiap kandidat C yang di-blok + konteks, rekonstruksi outcome token
    yang masih hidup, OOS split-waktu setelah n>=20 close rekonstruksi.

Kontrak keselamatan (sama dgn K144):
  * TIDAK mengubah keputusan trading — hanya append baris JSON ke
    logs/regime_shadow_cdist_blocked.jsonl. Tidak menyentuh state/jurnal/posisi.
  * Fail-open: semua error ditelan (return None) — loop trading tak terganggu.
  * Rollback: config.shadow_cdist_blocked_enabled=False + restart (1 flag).

Baris yang ditulis (saat NOTE 'distribusi terdeteksi' dikembalikan lane C):
  ts, iso, token16, symbol, lower_high_count, retrace_pct, absorb_bars,
  px (bar close), mcap_usd (live bila ada, fallback snapshot strategy).
  Outcome dihitung terpisah (join token16 vs kline baru/state bila token masih
  hidup) — TIDAK di sini.

  K151 (07/11, permintaan operator): row kini bawa SNAPSHOT buy/sell
  DexScreener (bs_m5/m15/h1 + buys/sells_h1 + liq_usd) diambil INLINE saat
  blokir (full_addr dari strategy wrapper, pacing >=3s, reuse
  shadow_bs_fetch._fetch_ds_txns; ds_src ok|pacing|no_addr|disabled|error).
  Tujuan: counterfactual gate distribusi bisa dibedakan — kandidat terblok
  yang masih buy-dominated = gate buang peluang; sell-dominated = gate benar.
  Flag: config.shadow_cdist_bs_enabled (rollback 1 flag). Pacing 3s + dedupe
  per jam aman utk volume blokir C tinggi (jauh di bawah kuota DS 300/mnt).
  """
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_cdist_blocked.jsonl"

# K150: bar 4h. Umur bar > 2x periode = basi (warm-up replay / data lama) → jangan catat.
BAR_PERIOD_S = 4 * 3600
MAX_BAR_AGE_S = 2 * BAR_PERIOD_S

# dedupe: 1 baris per (token16, jam) — kandidat C bisa muncul ulang tiap cycle
SEEN: set = set()
SEEN_MAX = 4096

# pacing DS (K151) — ala shadow_ind_exit.py
_DS_MIN_INTERVAL_S = 3.0
_DS_LAST = {"ts": 0.0}
_ds_fetch = None  # indirection utk test (monkeypatch tanpa network)


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def _get_ds(full_addr: str):
    """Fetch DS txns dgn pacing. Return (dict|None, ds_src). Tak pernah raise."""
    try:
        now = time.time()
        if now - _DS_LAST["ts"] < _DS_MIN_INTERVAL_S:
            return None, "pacing"
        global _ds_fetch
        if _ds_fetch is None:
            from .shadow_bs_fetch import _fetch_ds_txns as _fn
            _ds_fetch = _fn
        _DS_LAST["ts"] = now
        return _ds_fetch(str(full_addr)), "ok"
    except Exception:
        return None, "error"


def observe_blocked(cfg, token16: str, symbol: str,
                    lower_high_count=None, retrace_pct=None, absorb_bars=None,
                    px=None, mcap_usd=None, ts: float | None = None,
                    bar_ts: float | None = None,
                    full_addr: str | None = None) -> dict | None:
    """Catat kandidat BUY C_POSTPUMP yang diblok gate distribusi. Aman: tak pernah raise.

    K150 (07/11): anti px-stale dari warm-up replay. Engine me-replay bar lama lewat
    on_bar saat restart (engine._new_strategy_warmed) → tanpa guard, baris tercatat
    dgn px = close bar LAMA + ts = wall clock (kasus FOBO 05/11: px 0.000417 close
    bar 28/10, outcome fiktif +688% di shadow_blocked_report). Solusi: caller wajib
    kirim bar_ts; bar dgn umur > MAX_BAR_AGE_S (2x bar 4h) ditolak — baris replay
    basi tidak pernah lolos, baris live (bar ≤ 2 periode) lolos semua.
    """
    try:
        if not getattr(cfg, "shadow_cdist_blocked_enabled", False):
            return None
        now = float(ts if ts is not None else time.time())
        if bar_ts is not None:
            try:
                bar_ts = float(bar_ts)
            except Exception:
                return None  # fail-honest: bar_ts rusak → jangan tulis px yang tak bisa diverifikasi
            if bar_ts <= 0 or (now - bar_ts) > MAX_BAR_AGE_S:
                return None  # bar basi (warm-up replay / data lama) → JANGAN catat
        k = (str(token16), round(now // 3600, 0))
        if k in SEEN:
            return None
        SEEN.add(k)
        if len(SEEN) > SEEN_MAX:
            SEEN.clear()

        # [K151] snapshot buy/sell DS — log-only, fail-open, pacing 3s
        ds, ds_src = None, "disabled"
        if getattr(cfg, "shadow_cdist_bs_enabled", False):
            if not full_addr:
                ds_src = "no_addr"
            else:
                ds, ds_src = _get_ds(full_addr)

        row = {
            "ts": round(now, 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "token16": str(token16),
            "symbol": str(symbol or ""),
            "lower_high_count": _f(lower_high_count),
            "retrace_pct": _f(retrace_pct),
            "absorb_bars": _f(absorb_bars),
            "px": _f(px),
            "mcap_usd": _f(mcap_usd),
            "bar_ts": (round(bar_ts, 1) if isinstance(bar_ts, float) else None),
            "bs_m5": (ds or {}).get("bs_m5"),
            "bs_m15": (ds or {}).get("bs_m15"),
            "bs_h1": (ds or {}).get("bs_h1"),
            "buys_h1": (ds or {}).get("buys_h1"),
            "sells_h1": (ds or {}).get("sells_h1"),
            "liq_usd": (ds or {}).get("liq_usd"),
            "ds_ok": ds is not None,
            "ds_src": ds_src,
        }
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=True) + "\n")
        return row
    except Exception:
        return None


def reset() -> None:
    """Test helper: lupakan dedupe."""
    SEEN.clear()
