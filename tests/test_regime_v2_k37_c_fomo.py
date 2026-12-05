# -*- coding: utf-8 -*-
"""K37 test — C_POSTPUMP fomo-holders gate.

Bukti journal: entry C saat Δholders > 150/cycle = FOMO crowd di puncak.
Hari ini (04/09): Δ>150 → 8 trade -$2.050; sejak K23 → 13 trade -$2.300.
Dengan gate: C hari ini +$1.001, sejak K23 +$951 (konsisten 2 periode).
Fail-open: data tidak ada → lolos.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.base import Event


def _ev(kind="BUY", regime="C_POSTPUMP", price=1.0):
    return Event(kind=kind, price=price, usd=1000.0, regime=regime, msg="t")


def test_fomo_blocked():
    """Δholders +1262 → blok (kasus 0x89314d -25.5%)."""
    out = engine._apply_c_fomo_gate(_ev(), 1262.0)
    assert out.kind == "NOTE" and "fomo" in out.msg, out


def test_dump_blocked():
    """K44: Δholders -1262 → blok (holders tumpah massal, belum bottom)."""
    out = engine._apply_c_fomo_gate(_ev(), -1262.0)
    assert out.kind == "NOTE" and "tumpah" in out.msg, out


def test_dump_edge_blocked():
    """K44: Δ -101 → blok; Δ -100 pas → lolos."""
    assert engine._apply_c_fomo_gate(_ev(), -101.0).kind == "NOTE"
    assert engine._apply_c_fomo_gate(_ev(), -100.0).kind == "BUY"


def test_normal_passes():
    """Δholders negatif/tenang → lolos (kasus UBIK/HOTDOG win)."""
    assert engine._apply_c_fomo_gate(_ev(), -54.0).kind == "BUY"
    assert engine._apply_c_fomo_gate(_ev(), 81.0).kind == "BUY"
    assert engine._apply_c_fomo_gate(_ev(), 0.0).kind == "BUY"


def test_exact_threshold_passes():
    """K44: Δ = 100 pas → lolos (bukan > cap); Δ=150 → blok (K37 lama sudah dinaikkan ke 100)."""
    assert engine._apply_c_fomo_gate(_ev(), 100.0).kind == "BUY"
    assert engine._apply_c_fomo_gate(_ev(), 150.0).kind == "NOTE"


def test_fail_open_no_data():
    """Holders delta tidak tersedia → lolos (fail-open, pola K9)."""
    assert engine._apply_c_fomo_gate(_ev(), None).kind == "BUY"


def test_other_regime_untouched():
    """B/D tidak tersentuh gate ini."""
    assert engine._apply_c_fomo_gate(_ev(regime="B_MOMENTUM"), 5000.0).kind == "BUY"
    assert engine._apply_c_fomo_gate(_ev(regime="D_MIGRATED"), 5000.0).kind == "BUY"


def test_sell_untouched():
    assert engine._apply_c_fomo_gate(_ev("SELL"), 9999.0).kind == "SELL"
