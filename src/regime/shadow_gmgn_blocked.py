# -*- coding: utf-8 -*-
"""SHADOW-GMGN-BLOCKED (K175, 15/11) — bayangan keputusan gate K84 GMGN security.
LOG-ONLY, NOL GATE (pola shadow_bvr_blocked.py K144/K149 & shadow_mkt_blocked.py
K148/K151).

Latar (audit filter ChatGPT 15/11, permintaan operator):
  * Gate K84 (honeypot / rug_ratio>0,3 / top10>60% / bundler>30% /
    sell_tax>10%) = satu-satunya gate besar TANPA lane shadow — semua gate
    lain (BVR K144, CDIST K145, MKT K148, FLOOR-ALT K147, DUP K158c) sudah
    punya counterfactual forward. Padahal K84 memblok 144 entry di log live.
  * Ambang ChatGPT (top10 <=25%, deployer <=3%) jauh lebih ketat dari 60%
    bot — vonis TIDAK BISA dari historis (kandidat terblok tidak punya
    kline/state = survivorship, sama dgn kasus K144). Jalur sah: catat
    SETIAP kandidat BUY yang di-blok K84 + snapshot DS, ukur ke depan,
    vonis OOS split-waktu setelah n>=30 close.
  * BONUS K175: field security yang SEJAK K84 di-parse tapi tak pernah
    dipakai/log di mana pun kini ikut di-row: wash_trading, rat_trader_rate,
    smart_degen_count, renowned_count. Data mentah dgn semua nilai field —
    vonis threshold (termasuk uji top10 25% vs 60%) di alat laporan, bukan
    di sini.

Kontrak keselamatan (sama dgn shadow_mkt_blocked.py):
  * TIDAK mengubah keputusan trading — hanya append baris JSON ke
    logs/regime_shadow_gmgn_blocked.jsonl. Tidak menyentuh state/jurnal/
    posisi; dipanggil SETELAH NOTE K84 terbentuk di blok try/except pass.
  * Fail-open: semua error ditelan (return None) — loop trading tak terganggu.
  * Rollback: config.shadow_gmgn_blocked_enabled=False + restart (1 flag).
  * sec (GmgnSecurity) dipass dari call-site engine — hasil CACHE K84
    (call kedua = cache-hit, nol subprocess ekstra); sec=None tetap
    menulis row dgn field None (fail-open).

Snapshot DS: reuse fetcher K140 dgn pacing >=3s ala K149/K151 (+ vol_*/chg_*
bila shadow_vol_snapshot_enabled). ds_src: ok|pacing|no_addr|disabled|error.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_gmgn_blocked.jsonl"

# dedupe: 1 baris per (token16, jam) — kandidat bisa muncul ulang tiap cycle
SEEN: set = set()
SEEN_MAX = 4096

# pacing DS (K149/K151) — blokir K84 jarang (144 sejak 18/09)
_DS_MIN_INTERVAL_S = 3.0
_DS_LAST = {"ts": 0.0}
_ds_fetch = None  # indirection utk test (monkeypatch tanpa network)


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def _get_ds(full_addr: str, with_vol: bool = False):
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
        return _ds_fetch(str(full_addr), with_vol=with_vol), "ok"
    except Exception:
        return None, "error"


def _sec_field(sec, name):
    """Ambil field GmgnSecurity dgn aman; sec None/bukan objek -> None."""
    try:
        return getattr(sec, name, None)
    except Exception:
        return None


def observe_blocked(cfg, st, token16: str, symbol: str, sec,
                    msg: str = "", ev_price=None, regime: str = "",
                    ts: float | None = None,
                    full_addr: str | None = None) -> dict | None:
    """Catat kandidat BUY yang di-blok K84 GMGN security gate. Aman: tak pernah raise."""
    try:
        if not getattr(cfg, "shadow_gmgn_blocked_enabled", False):
            return None
        now = float(ts if ts is not None else time.time())
        k = (str(token16), round(now // 3600, 0))
        if k in SEEN:
            return None
        SEEN.add(k)
        if len(SEEN) > SEEN_MAX:
            SEEN.clear()

        bars = getattr(st, "bars_4h", None) or []
        # [K149/K151 pola] snapshot buy/sell DS — log-only, fail-open, pacing 3s
        # [K153] with_vol: + volume USD & priceChange (respons sama, nol call ekstra)
        with_vol = bool(getattr(cfg, "shadow_vol_snapshot_enabled", False))
        ds, ds_src = None, "disabled"
        if getattr(cfg, "shadow_gmgn_bs_enabled", False):
            if not full_addr:
                ds_src = "no_addr"
            else:
                ds, ds_src = _get_ds(full_addr, with_vol=with_vol)
        row = {
            "ts": round(now, 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "token16": str(token16),
            "symbol": str(symbol or ""),
            "regime": str(regime or ""),
            "entry_px": _f(ev_price),
            "msg": str(msg or "")[:160],
            "mcap_usd": _f(getattr(st, "mcap_usd", None)),
            "n_bars": len(bars),
            # nilai mentah field security (vonis threshold di laporan)
            "top10": _f(_sec_field(sec, "top10_holder_rate")),
            "bundler": _f(_sec_field(sec, "bundler_rate")),
            "rug_ratio": _f(_sec_field(sec, "rug_ratio")),
            "sell_tax": _f(_sec_field(sec, "sell_tax")),
            "is_honeypot": _sec_field(sec, "is_honeypot"),
            # [K175] field terbuang sejak K84 — kini terekam utk analisis
            "wash_trading": _sec_field(sec, "wash_trading"),
            "rat_trader_rate": _f(_sec_field(sec, "rat_trader_rate")),
            "smart_degen_count": _sec_field(sec, "smart_degen_count"),
            "renowned_count": _sec_field(sec, "renowned_count"),
            "sec_ok": sec is not None,
            "bs_m5": (ds or {}).get("bs_m5"),
            "bs_m15": (ds or {}).get("bs_m15"),
            "bs_h1": (ds or {}).get("bs_h1"),
            "buys_h1": (ds or {}).get("buys_h1"),
            "sells_h1": (ds or {}).get("sells_h1"),
            "liq_usd": (ds or {}).get("liq_usd"),
            # [K153] volume USD + priceChange (bila flag on, else tidak ada key)
            **{k2: (ds or {}).get(k2) for k2 in
               ("vol_m5", "vol_m15", "vol_h1", "chg_m5", "chg_m15", "chg_h1")
               if with_vol},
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
