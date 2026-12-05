# -*- coding: utf-8 -*-
"""K13 test — live-SL monitor: exit SEKARANG saat live px menembus SL
(bar-based telat 1-4 jam; bukti 0x714442 -38,7% vs SL -15%, VLR pending).

Scope ketat: hanya SL hard. Trailing/TP tetap bar-based. SELL dicatat di
harga live asli (bukan harga SL palsu) → realized jujur.
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime.engine import _live_sl_exit
from regime.base import Event, OpenPosition


class _Strat:
    regime = "C_POSTPUMP"
    def __init__(self, pos):
        self.pos = pos


def _pos(entry=0.0001, sl=0.000065):
    return OpenPosition(price=entry, ts=time.time(), sl_px=sl, bars=0, max_bars=42)


def test_live_below_sl_triggers_exit():
    s = _Strat(_pos(entry=0.0001, sl=0.000065))
    ev = _live_sl_exit({"_live_px": None}, s, 0.0000453)
    assert ev is not None and ev.kind == "SELL", ev
    assert ev.price == 0.0000453, "exit harus di harga LIVE asli"
    assert ev.outcome_pct is not None and ev.outcome_pct < 0


def test_live_above_sl_no_exit():
    s = _Strat(_pos(entry=0.0001, sl=0.000065))
    ev = _live_sl_exit({}, s, 0.0000700)
    assert ev is None


def test_live_equals_sl_triggers():
    s = _Strat(_pos(entry=0.0001, sl=0.000065))
    ev = _live_sl_exit({}, s, 0.000065)
    assert ev is not None and ev.kind == "SELL"


def test_no_position():
    s = _Strat(None)
    assert _live_sl_exit({}, s, 0.0000400) is None


def test_no_sl():
    p = _pos()
    p.sl_px = None
    s = _Strat(p)
    assert _live_sl_exit({}, s, 0.000001) is None


def test_zero_px():
    s = _Strat(_pos())
    assert _live_sl_exit({}, s, 0.0) is None
    assert _live_sl_exit({}, s, None) is None


def test_outcome_pct_uses_live_price():
    """Jurnal harus mencatat outcome berdasar harga live asli (jujur)."""
    s = _Strat(_pos(entry=0.0001, sl=0.000065))
    ev = _live_sl_exit({}, s, 0.0000500)  # -50% dari entry
    assert abs(ev.outcome_pct - (-50.0)) < 0.1, ev.outcome_pct
