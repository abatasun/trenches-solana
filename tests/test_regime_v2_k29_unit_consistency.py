# -*- coding: utf-8 -*-
"""K29 test — unit-consistency: token-as-quote pool → bars = satuan BASE.

Bukti (04/09): Rabbit 0xcd1cca2b jadi QUOTE di pool terbesar WYFI/Rabbit
($1.6M liq). OHLCV pool = harga WYFI dalam USD → entry Rabbit tercatat
@ $17.84 (harga WYFI), harga Rabbit sebenarnya $0.00058 (30.000x salah).
SL $14.27 vs live px $0.00058 = lintas satuan → K13 never-trigger.
Fix: flag _unit_mismatch → BUY baru diblok (K9b path), K13 live-SL di-skip
(bar-based exit-only tetap jalan dgn unit internal konsisten).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.base import Event
from regime.state import TokenState


def _ev(kind="BUY", regime="D_MIGRATED", price=1.0):
    return Event(kind=kind, price=price, regime=regime, msg="t")


def _st(unit_mismatch=False, ghost=False, bars=None):
    st = TokenState(token="0xabc", symbol="T", pool_address="0xpool")
    st._unit_mismatch = unit_mismatch
    st._ghost = ghost
    st.bars_4h = bars or [[1000, 1.0, 1.1, 0.9, 1.0, 100]]
    return st


def test_unit_mismatch_blocks_buy():
    """BUY pada token-as-quote pool diblok (kasus Rabbit @ $17.8 = harga WYFI)."""
    out = engine._apply_live_dev_gate(_ev(), _st(unit_mismatch=True))
    assert out.kind == "NOTE", out
    assert "unit mismatch" in out.msg


def test_unit_mismatch_sell_untouched():
    """SELL selalu lolos (exit tidak boleh diblok)."""
    out = engine._apply_live_dev_gate(_ev("SELL"), _st(unit_mismatch=True))
    assert out.kind == "SELL", out


def test_no_mismatch_normal_path():
    """Tanpa mismatch → gate jalan normal (deviasi kecil = lolos)."""
    out = engine._apply_live_dev_gate(_ev(price=1.0), _st(unit_mismatch=False))
    assert out.kind == "BUY", out


def test_ghost_still_blocks():
    """K24 ghost tetap terdeteksi (urutan cek tidak rusak oleh K29)."""
    out = engine._apply_live_dev_gate(_ev(), _st(ghost=True))
    assert out.kind == "NOTE", out
    assert "ghost" in out.msg


def test_unit_mismatch_attr_default_absent():
    """TokenState tanpa attr _unit_mismatch (state lama) → tidak crash, lolos."""
    st = TokenState(token="0xabc", symbol="T", pool_address="0xp")
    st.bars_4h = [[1000, 1.0, 1.1, 0.9, 1.0, 100]]
    out = engine._apply_live_dev_gate(_ev(), st)
    assert out.kind == "BUY", out
