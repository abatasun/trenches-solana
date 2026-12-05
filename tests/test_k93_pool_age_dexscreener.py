# -*- coding: utf-8 -*-
"""K93 (05/10) — pool_created_ts dari DexScreener pairCreatedAt.

BUG: jalur Gecko pool metadata kena 429 (kuota per-IP) → fetch_token_state
masuk fallback DexScreener, dan `_dexscreener_snapshot` TIDAK mengembalikan
umur pool → pool_created_ts selalu None → age_s() None →
`migrated = launchpad and age>72j` tak pernah True → regime D_MIGRATED
(yang order k-2 setelah DEAD) MATI TOTAL. Bukti produksi: 643/704 state file
created=None, D BUY terakhir 17/09, semua D kandidat SKIP
(ghost/stale/D-cap/vol_ratio).

FIX: pakai `pairCreatedAt` dari response DexScreener yang SUDAH di-fetch
(0 call tambahan) → pool_created_ts terisi tanpa butuh kuota Gecko.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import regime.engine as engine
from regime.classifier import REGIME_D, classify
from regime.config import RegimeConfig
from regime.state import TokenState

MS = 1786237974000          # pairCreatedAt ms epoch (contoh nyata pool RH)
CREATED_TS = MS / 1000.0


def _cfg():
    return RegimeConfig()


def _prev(launchpad="pons_v2", token="0xdeadbe"):
    st = TokenState(token=token, symbol="TEST", pool_address="0xpool")
    st.bars_4h = [[1786000000, 1.0, 1.0, 1.0, 0.5, 10.0]]
    st.launchpad = launchpad
    return st


def _patch_gecko_down(monkeypatch):
    def boom(*a, **k):
        raise OSError("HTTP Error 429: Too Many Requests")
    monkeypatch.setattr(engine, "_gecko_json", boom)
    monkeypatch.setattr(engine, "_fetch_holders", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_fetch_gmgn_info", lambda *a, **k: {})


def _ds_snap(created_ms):
    return {"price": 0.5, "mcap": 100000.0, "liq": 5000.0, "vol24": 100.0,
            "pair": "0xpool", "dex": "uniswap", "created_ms": created_ms}


# ---------- 1. snapshot DexScreener membawa pairCreatedAt ----------
def test_dexscreener_snapshot_exposes_pair_created_at(monkeypatch):
    payload = {"pairs": [{"pairAddress": "0xpool", "priceUsd": "0.5",
                          "fdv": 100000.0, "liquidity": {"usd": 5000.0},
                          "volume": {"h24": 100.0}, "dexId": "uniswap",
                          "pairCreatedAt": MS}]}

    class _R:
        def read(self):
            return json.dumps(payload).encode()

    monkeypatch.setattr(engine.urllib.request, "urlopen", lambda *a, **k: _R())
    snap = engine._dexscreener_snapshot("0xtok")
    assert snap is not None
    assert snap["created_ms"] == MS


# ---------- 2. fallback mengisi pool_created_ts + membuka D_MIGRATED ----------
def test_fallback_fills_pool_created_ts(monkeypatch):
    _patch_gecko_down(monkeypatch)
    monkeypatch.setattr(engine, "_dexscreener_snapshot",
                        lambda *a, **k: _ds_snap(MS))
    st = engine.fetch_token_state(_cfg(), "0xdeadbe", "TEST", "0xpool", _prev())
    assert st is not None
    assert st.pool_created_ts == CREATED_TS
    assert st.age_s() is not None and st.age_s() > 72 * 3600
    assert st.migrated is True
    assert classify(st, _cfg()) == REGIME_D


def test_young_pool_not_migrated(monkeypatch):
    """Umur pool < 72j → launchpad belum cukup, tetap bukan D (guard tak jebol)."""
    import time as _t
    _patch_gecko_down(monkeypatch)
    fresh_ms = (_t.time() - 3600) * 1000.0      # 1 jam
    monkeypatch.setattr(engine, "_dexscreener_snapshot",
                        lambda *a, **k: _ds_snap(fresh_ms))
    st = engine.fetch_token_state(_cfg(), "0xdeadbe", "TEST", "0xpool", _prev())
    assert st is not None
    assert st.pool_created_ts is not None
    assert st.migrated is False
    assert classify(st, _cfg()) != REGIME_D


# ---------- 3. backward-compat: DS tanpa pairCreatedAt ----------
def test_missing_pair_created_at_stays_none(monkeypatch):
    _patch_gecko_down(monkeypatch)
    monkeypatch.setattr(engine, "_dexscreener_snapshot",
                        lambda *a, **k: _ds_snap(None))
    st = engine.fetch_token_state(_cfg(), "0xdeadbe", "TEST", "0xpool", _prev())
    assert st is not None
    assert st.pool_created_ts is None
    assert st.age_s() is None
    assert st.migrated is False


# ---------- 4. persist: created tidak hilang saat fallback berikutnya kosong ----
def test_created_ts_persists_when_next_fetch_has_none(monkeypatch):
    _patch_gecko_down(monkeypatch)
    monkeypatch.setattr(engine, "_dexscreener_snapshot",
                        lambda *a, **k: _ds_snap(None))
    prev = _prev()
    prev.pool_created_ts = CREATED_TS
    st = engine.fetch_token_state(_cfg(), "0xdeadbe", "TEST", "0xpool", prev)
    assert st is not None
    assert st.pool_created_ts == CREATED_TS
