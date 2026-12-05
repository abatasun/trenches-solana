# -*- coding: utf-8 -*-
"""K33 test — adaptasi trenches.rs: (1) price-impact cap di K7, (2) dev-stats ctx.

Bukti: PIXELCAT entry $1.000 di pool $48.5K = impact ~1% ok; pool $8K = impact
12.5% → self-move harga (spike palsu +836% kasus K32 dari pool tipis).
Creator rug-history (dev_launch_count, dev_twitter_tokens) direkam di ctx —
data awal: dev serial aktif +$200 vs dev baru -$596 (n=16, JANGAN gate).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.base import Event


def _ev(kind="BUY", price=1.0, usd=1000.0):
    return Event(kind=kind, price=price, usd=usd, regime="C_POSTPUMP", msg="t")


def test_impact_ok_below_cap():
    """$1.000 di pool $100K = impact 0.5% → lolos."""
    out = engine._apply_liq_gate(_ev(), 100_000.0, 20_000.0, trade_usd=1000.0)
    assert out.kind == "BUY", out


def test_impact_blocked_above_cap():
    """$1.000 di pool $8K = impact 6.25% > 5% → blok (self-move prevention)."""
    out = engine._apply_liq_gate(_ev(), 8_000.0, 5_000.0, trade_usd=1000.0)
    assert out.kind == "NOTE", out
    assert "price impact" in out.msg


def test_impact_exact_cap_passes():
    """$1.000 di pool $10K = impact exactly 5% → lolos (bukan > cap)."""
    out = engine._apply_liq_gate(_ev(), 10_000.0, 5_000.0, trade_usd=1000.0)
    assert out.kind == "BUY", out


def test_liq_gate_still_first():
    """Liq di bawah min tetap blok duluan (pesan liquidity, bukan impact)."""
    out = engine._apply_liq_gate(_ev(), 4_000.0, 20_000.0, trade_usd=1000.0)
    assert out.kind == "NOTE" and "liquidity" in out.msg


def test_sell_untouched():
    out = engine._apply_liq_gate(_ev("SELL"), 4_000.0, 20_000.0, trade_usd=1000.0)
    assert out.kind == "SELL"


def test_impact_disabled_without_usd():
    """Tanpa trade_usd → hanya liq gate (backward compat)."""
    out = engine._apply_liq_gate(_ev(), 8_000.0, 5_000.0, trade_usd=None)
    assert out.kind == "BUY", out
