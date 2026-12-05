# -*- coding: utf-8 -*-
"""K33/R1 (10/10) — cap price-impact entry WAJIB dibaca dari config, bukan literal.

Konteks keputusan: replay OOS path-sama + jurnal-wide (sidecar-aware, n=429)
menunjukkan hanya ambang ec <= 2,5% (<=> max_impact 1,1%) yang OOS-positif di
dua dataset. Karena itu cap 5,0% diturunkan ke 1,1% DAN dijadikan parameter
config supaya bisa di-rollback satu konstanta + restart.

Relasi yang diuji: est_impact = usd/(2*liq)*100 ; ec = 0.3 + 2*est_impact.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.base import Event
from regime.config import RegimeConfig


def _ev(kind="BUY", price=1.0, usd=1000.0):
    return Event(kind=kind, price=price, usd=usd, regime="C_POSTPUMP", msg="t")


# ═════════ config sebagai sumber kebenaran ═════════
def test_config_has_impact_cap_1_1():
    """Nilai aktif = 1,1% (keputusan R1 10/10), reversible satu konstanta."""
    assert RegimeConfig().max_impact_pct == 1.1


def test_config_is_frozen():
    """Cap tidak boleh bisa diubah runtime — restart adalah satu-satunya jalur."""
    cfg = RegimeConfig()
    try:
        cfg.max_impact_pct = 5.0
    except Exception:
        return
    raise AssertionError("RegimeConfig harus frozen (imutabel)")


def test_engine_call_site_passes_config_value():
    """Guard sumber: call site mengoper cfg.max_impact_pct (bukan literal/default)."""
    src = (engine.__file__ and open(engine.__file__, encoding="utf-8").read()) or ""
    assert "max_impact_pct=cfg.max_impact_pct" in src, \
        "engine harus mengoper cfg.max_impact_pct ke _apply_liq_gate"


# ═════════ efek perilaku pada batas 1,1% ═════════
def test_boundary_just_above_cap_blocked():
    """usd $1.000 di pool $45.000 → impact 1,111% > 1,1% → NOTE SKIP."""
    out = engine._apply_liq_gate(_ev(), 45_000.0, 5_000.0,
                                 trade_usd=1000.0,
                                 max_impact_pct=RegimeConfig().max_impact_pct)
    assert out.kind == "NOTE", out
    assert "price impact" in out.msg
    assert "cap 1.1%" in out.msg          # label log harus jujur (bukan "cap 1%")


def test_boundary_just_below_cap_passes():
    """usd $1.000 di pool $45.455 → impact 1,0999% <= 1,1% → lolos."""
    out = engine._apply_liq_gate(_ev(), 45_455.0, 5_000.0,
                                 trade_usd=1000.0,
                                 max_impact_pct=RegimeConfig().max_impact_pct)
    assert out.kind == "BUY", out


def test_cap_equivalent_to_ec_2_5():
    """Cap 1,1% <=> entry_cost (ec) <= 2,5% pada batas liquditas acuan."""
    liq = 45_455.0
    est = 1000.0 / (liq * 2) * 100
    ec = engine.estimate_cost_pct(1000.0, liq)
    assert abs(est - 1.1) < 5e-3, est
    assert abs(ec - 2.5) < 1e-2, ec
    assert abs(ec - (0.3 + 2 * est)) < 1e-9


def test_pool_45k_now_blocked_was_allowed_before():
    """Pool $45K: dulu lolos (impact 1,11% < 5%), sekarang ditolak → inti R1."""
    old = engine._apply_liq_gate(_ev(), 45_000.0, 5_000.0, trade_usd=1000.0,
                                 max_impact_pct=5.0)
    new = engine._apply_liq_gate(_ev(), 45_000.0, 5_000.0, trade_usd=1000.0,
                                 max_impact_pct=1.1)
    assert old.kind == "BUY"
    assert new.kind == "NOTE"


# ═════════ backward-compat: fungsi murni tetap 5,0% bila tak dioper ═════════
def test_pure_default_unchanged():
    """Default param tetap 5,0% → tes K33 lama (tests/test_regime_v2_k33_*) tetap sah."""
    out = engine._apply_liq_gate(_ev(), 10_000.0, 5_000.0, trade_usd=1000.0)
    assert out.kind == "BUY"           # impact 5,0% tepat → lolos (bukan > cap)
    out2 = engine._apply_liq_gate(_ev(), 8_000.0, 5_000.0, trade_usd=1000.0)
    assert out2.kind == "NOTE"         # impact 6,25% > 5%


def test_liq_gate_still_first_with_new_cap():
    """Liq < min tetap menang duluan atas impact (pesan 'liquidity')."""
    out = engine._apply_liq_gate(_ev(), 4_000.0, 20_000.0, trade_usd=1000.0,
                                 max_impact_pct=1.1)
    assert out.kind == "NOTE" and "liquidity" in out.msg


def test_sell_untouched_with_new_cap():
    out = engine._apply_liq_gate(_ev("SELL"), 4_000.0, 20_000.0, trade_usd=1000.0,
                                 max_impact_pct=1.1)
    assert out.kind == "SELL"
