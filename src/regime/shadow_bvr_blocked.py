# -*- coding: utf-8 -*-
"""SHADOW-BVR-BLOCKED (K144, 04/11) — bayangan keputusan gate B-quality vr<1,0.
LOG-ONLY, NOL GATE (pola shadow_vr_entry.py K137 & shadow_exit.py 13/10).

Latar (kajian OOS 04/11, permintaan operator):
  * Gate B quality vr<1,0 = penghambat entry terbesar lane B (611 blocked
    vr<1,0 vs 475 lolos, sejak 01/10). Kajian historis counterfactual
    MUSTAHIL: 0/92 token terblok masih punya kline (survivorship cache) dan
    0/92 punya regime_state file — populasi hilang; realized B hanya n=4
    close (jauh di bawah ambang n>=20).
  * Satu-satunya jalur sah: catat SETIAP kandidat BUY B yang di-blok gate
    (vr, mcap, alasan) + snapshot bar, ukur ke depan, vonis OOS split-waktu
    setelah n>=20 close yang bisa direkonstruksi via state/token masih hidup.

Kontrak keselamatan (sama dgn shadow_vr_entry.py):
  * TIDAK mengubah keputusan trading — hanya append baris JSON ke
    logs/regime_shadow_bvr_blocked.jsonl. Tidak menyentuh state/jurnal/posisi.
  * Fail-open: semua error ditelan (return None) — loop trading tak terganggu.
  * Rollback: config.shadow_bvr_blocked_enabled=False + restart (1 flag).

Baris yang ditulis (saat B-quality NOTE memblokir BUY B):
  ts, iso, token16, symbol, vr (None bila data kosong), mcap_usd, entry_px,
  msg (alasan gate: vr<1.0 | KOSONG | mcap), n_bars.
  Outcome dihitung terpisah (join token16+ts vs jurnal/state bila token
  masih hidup) oleh alat laporan — TIDAK di sini.

K149 (07/11, permintaan operator): BVR rows kini bawa SNAPSHOT buy/sell
DexScreener (bs_m5/m15/h1 + buys/sells_h1 + liq_usd) diambil INLINE saat
blokir (full_addr dari engine loop, pacing >=3s antar fetch, reuse
shadow_bs_fetch._fetch_ds_txns). Tujuan: bedakan kandidat terblok vr<1,0
masih buy-dominated (gate buang peluang) vs sudah sell-dominated
(gate benar). ds_src: ok|pacing|no_addr|disabled|error; ds_ok=True hanya
bila fetch sukses. Flag: config.shadow_bvr_bs_enabled (rollback 1 flag).

K153 (07/11, kasus VOLT): tx-count DS buy-dominated (h1 23:3, h24 243:26)
tapi harga -4% → distribusi whale (buy kecil banyak, sell besar sedikit)
tak terbaca dari tx-count. Bila config.shadow_vol_snapshot_enabled=True,
row kini juga bawa vol_m5/m15/h1 (volume USD) + chg_m5/m15/h1 (% harga)
dari RESPONS DS YANG SAMA (nol call tambahan, pacing & fail-open tetap).
Log-only, NOL efek keputusan. Rollback: shadow_vol_snapshot_enabled=False.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_bvr_blocked.jsonl"

# dedupe: 1 baris per (token16, jam) — kandidat B bisa muncul ulang tiap cycle
SEEN: set = set()
SEEN_MAX = 4096

# pacing DS (K149) — ala shadow_ind_exit.py; blokir B jarang (~0,75/jam)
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


def observe_blocked(cfg, st, token16: str, symbol: str, vr, msg: str = "",
                    ev_price=None, ts: float | None = None,
                    full_addr: str | None = None) -> dict | None:
    """Catat kandidat BUY B_MOMENTUM yang diblok B-quality gate. Aman: tak pernah raise."""
    try:
        if not getattr(cfg, "shadow_bvr_blocked_enabled", False):
            return None
        now = float(ts if ts is not None else time.time())
        k = (str(token16), round(now // 3600, 0))
        if k in SEEN:
            return None
        SEEN.add(k)
        if len(SEEN) > SEEN_MAX:
            SEEN.clear()

        bars = getattr(st, "bars_4h", None) or []
        # [K149] snapshot buy/sell DS — log-only, fail-open, pacing 3s
        # [K153] with_vol: + volume USD & priceChange (respons sama, nol call ekstra)
        with_vol = bool(getattr(cfg, "shadow_vol_snapshot_enabled", False))
        ds, ds_src = None, "disabled"
        if getattr(cfg, "shadow_bvr_bs_enabled", False):
            if not full_addr:
                ds_src = "no_addr"
            else:
                ds, ds_src = _get_ds(full_addr, with_vol=with_vol)
        row = {
            "ts": round(now, 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "token16": str(token16),
            "symbol": str(symbol or ""),
            "vr": _f(vr),                 # None = data volume belum cukup
            "mcap_usd": _f(getattr(st, "mcap_usd", None)),
            "entry_px": _f(ev_price),
            "msg": str(msg or "")[:120],
            "n_bars": len(bars),
            "bs_m5": (ds or {}).get("bs_m5"),
            "bs_m15": (ds or {}).get("bs_m15"),
            "bs_h1": (ds or {}).get("bs_h1"),
            "buys_h1": (ds or {}).get("buys_h1"),
            "sells_h1": (ds or {}).get("sells_h1"),
            "liq_usd": (ds or {}).get("liq_usd"),
            # [K153] volume USD + priceChange (bila flag on, else tidak ada key)
            **{k: (ds or {}).get(k) for k in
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
