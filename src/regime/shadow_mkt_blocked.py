# -*- coding: utf-8 -*-
"""SHADOW-MARKET-BLOCKED (K148, 06/11) — bayangan keputusan gate market-dump K11(ii).
LOG-ONLY, NOL GATE (pola shadow_bvr_blocked.py K144 & shadow_vr_entry.py K137).

Latar (permintaan operator 06/11):
  * Gate K11(ii) memblok SEMUA BUY baru saat global mcap 24h < -3%.
    Ia jalan BAWAH gate B-quality (token-level), jadi kandidat yang sampai ke
    sini sudah lolos kualitas token — sampel yang diblok murni efek environment.
  * Untuk menilai biaya/opportunity-cost gate ini butuh counterfactual:
    "kandidat yang di-blok saat dump — seandainya lolos, menang/rugi berapa?"
    Historis mustahil direkonstruksi (state token hilang) → ukur FORWARD.

Kontrak keselamatan (sama dgn shadow_bvr_blocked.py):
  * TIDAK mengubah keputusan trading — hanya append baris JSON ke
    logs/regime_shadow_mkt_blocked.jsonl. Tidak menyentuh state/jurnal/posisi.
  * Fail-open: semua error ditelan (return None) — loop trading tak terganggu.
  * Rollback: config.shadow_mkt_blocked_enabled=False + restart (1 flag).

Baris yang ditulis (saat market-dump NOTE memblokir BUY):
  ts, iso, token16, symbol, mcap_24h_pct (global saat itu), dump_pct (ambang),
  mcap_usd (token), entry_px, regime, msg, n_bars.
  Outcome dihitung terpisah (join token16+ts; harga token dipantau alat
  laporan) — TIDAK di sini.

K151 (07/11, permintaan operator): row kini bawa SNAPSHOT buy/sell
DexScreener (bs_m5/m15/h1 + buys/sells_h1 + liq_usd) diambil INLINE saat
blokir (full_addr dari engine loop, pacing >=3s, reuse
shadow_bs_fetch._fetch_ds_txns; ds_src ok|pacing|no_addr|disabled|error).
Tujuan: counterfactual market-gate bisa dibedakan — terblok saat dump tapi
masih buy-dominated = gate buang peluang; sell-dominated = gate benar.
Flag: config.shadow_mkt_bs_enabled (rollback 1 flag).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_mkt_blocked.jsonl"

# dedupe: 1 baris per (token16, jam) — kandidat bisa muncul ulang tiap cycle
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


def observe_blocked(cfg, st, token16: str, symbol: str, mcap_24h_pct,
                    dump_pct: float, msg: str = "", ev_price=None,
                    regime: str = "", ts: float | None = None,
                    full_addr: str | None = None) -> dict | None:
    """Catat kandidat BUY yang diblok market-dump gate. Aman: tak pernah raise."""
    try:
        if not getattr(cfg, "shadow_mkt_blocked_enabled", False):
            return None
        now = float(ts if ts is not None else time.time())
        k = (str(token16), round(now // 3600, 0))
        if k in SEEN:
            return None
        SEEN.add(k)
        if len(SEEN) > SEEN_MAX:
            SEEN.clear()

        bars = getattr(st, "bars_4h", None) or []
        # [K151] snapshot buy/sell DS — log-only, fail-open, pacing 3s
        ds, ds_src = None, "disabled"
        if getattr(cfg, "shadow_mkt_bs_enabled", False):
            if not full_addr:
                ds_src = "no_addr"
            else:
                ds, ds_src = _get_ds(full_addr)
        row = {
            "ts": round(now, 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "token16": str(token16),
            "symbol": str(symbol or ""),
            "mcap_24h_pct": _f(mcap_24h_pct),   # global saat blok
            "dump_pct": _f(dump_pct),
            "mcap_usd": _f(getattr(st, "mcap_usd", None)),
            "entry_px": _f(ev_price),
            "regime": str(regime or ""),
            "msg": str(msg or "")[:120],
            "n_bars": len(bars),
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
