# -*- coding: utf-8 -*-
"""K23 test — B_MOMENTUM quality gate (mcap + vol_ratio).

Bukti (03/09, 22 trade B): 8/8 entry dgn vol_ratio < 1.0 = LOSS (-$1.077;
momentum tanpa konfirmasi volume). mcap < $2.5M = rugpull ($1 -100% x2,
DOGE-1). A/B counterfactual: gate net saving +$1.208, realized
-$1.323 -> -$115. Keputusan user: perbaiki strategi, bukan disable.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.base import Event


def _ev(kind="BUY", regime="B_MOMENTUM", price=1.0):
    return Event(kind=kind, price=price, regime=regime, msg="t")


def test_b_gate_blocks_low_mcap():
    """$1 -100% x2 @ mcap 1.1M/2.3M — entry mikro diblok."""
    out = engine._apply_b_quality_gate(_ev(), mcap_usd=2.3e6, vol_ratio=1.5)
    assert out.kind == "NOTE", out
    assert "mcap" in out.msg


def test_b_gate_blocks_declining_volume():
    """0x714442 -38.7% x2 @ vol 0.56-0.72 — momentum palsu diblok."""
    out = engine._apply_b_quality_gate(_ev(), mcap_usd=30e6, vol_ratio=0.72)
    assert out.kind == "NOTE", out
    assert "vol_ratio" in out.msg


def test_b_gate_allows_quality_entry():
    """0x714442 +35.1% @ mcap 21M vol 3.41 — entry berkualitas lolos."""
    out = engine._apply_b_quality_gate(_ev(), mcap_usd=21e6, vol_ratio=3.41)
    assert out.kind == "BUY", out


def test_b_gate_allows_missing_vol_ratio():
    """[K132 04/11 DIGANTI] vol_ratio None -> SKIP (fail-closed).
    Dulu: None lolos (K9 "hanya blok kalau bukti ada"). Pelajaran RYFT
    04/11: entry $10.000 tanpa konfirmasi volume -> -$913. Bukti OOS:
    bucket vr-kosong -$742 WR 11%, OOS -$913 kolateral $0."""
    out = engine._apply_b_quality_gate(_ev(), mcap_usd=100e6, vol_ratio=None,
                                       vol_none_gate=True)
    assert out.kind == "NOTE", out
    assert "KOSONG" in out.msg


def test_b_gate_missing_vol_ratio_flag_off_legacy():
    """Flag off -> perilaku lama (None lolos) — jalur rollback K132."""
    out = engine._apply_b_quality_gate(_ev(), mcap_usd=100e6, vol_ratio=None,
                                       vol_none_gate=False)
    assert out.kind == "BUY", out


def test_b_gate_only_b_momentum():
    """C_POSTPUMP & D_MIGRATED tidak boleh tersentuh (C = edge positif)."""
    out = engine._apply_b_quality_gate(_ev("BUY", "C_POSTPUMP"),
                                       mcap_usd=1e6, vol_ratio=0.1)
    assert out.kind == "BUY", out
    out = engine._apply_b_quality_gate(_ev("BUY", "D_MIGRATED"),
                                       mcap_usd=1e6, vol_ratio=0.1)
    assert out.kind == "BUY", out


def test_b_gate_sell_untouched():
    """SELL selalu lolos (exit tidak boleh pernah diblok)."""
    out = engine._apply_b_quality_gate(_ev("SELL"), mcap_usd=1e6, vol_ratio=0.1)
    assert out.kind == "SELL", out


def test_b_gate_exact_thresholds():
    """Tepat di ambang = lolos (>= semantics)."""
    out = engine._apply_b_quality_gate(_ev(), mcap_usd=5_000_000.0,
                                       vol_ratio=1.0)
    assert out.kind == "BUY", out
