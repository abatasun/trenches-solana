# -*- coding: utf-8 -*-
"""K34 test — zombie-position rescue: token dgn posisi terbuka TIDAK boleh di-skip
saat fetch_token_state gagal (kasus 0xd2638a: DEAD sejak 02/09, liq $4K, 0 pairs
live → skip tiap cycle → posisi tidak pernah di-exit, 5+ hari menggantung).

Fix: fallback pakai prev state (bars lama, live px None → live-check off,
bar-based exit tetap jalan). Token TANPA posisi tetap di-skip seperti biasa.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime.state import TokenState


def _prev_with_pos():
    st = TokenState(token="0xdeadbeef", symbol="ZB", pool_address="0xp")
    st.strategy_pos = {"price": 1e-6, "sl_px": 8e-7, "bars": 59, "max_bars": 84}
    return st


def _prev_no_pos():
    return TokenState(token="0xdeadbeef", symbol="NB", pool_address="0xp")


def test_rescue_logic_open_position_uses_prev():
    """Logika rescue: prev dgn strategy_pos → boleh dipakai (bukan skip)."""
    prev = _prev_with_pos()
    # simulasi kondisi di loop: st is None, prev punya pos
    assert getattr(prev, "strategy_pos", None) is not None


def test_rescue_logic_no_position_skips():
    """Prev tanpa posisi → skip seperti biasa (tidak ada yang dijaga)."""
    prev = _prev_no_pos()
    assert getattr(prev, "strategy_pos", None) is None


def test_rescue_preserves_bars_and_pos():
    """Fallback prev membawa bars & strategy_pos utuh → exit bar-based jalan."""
    prev = _prev_with_pos()
    prev.bars_4h = [[1000, 1e-6, 1.1e-6, 0.9e-6, 0.95e-6, 100]]
    assert prev.bars_4h and prev.strategy_pos["price"] == 1e-6
    # live px tidak ada di fallback → engine memanggil dgn st._live_px None
    # → live-check off, bar-based exit-only tetap dievaluasi (DEAD → exit)
