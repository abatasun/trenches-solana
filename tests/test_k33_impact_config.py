# -*- coding: utf-8 -*-
"""K33/R1 (10/10) + K98 (14/10) — cap price-impact ENTRY WAJIB dibaca dari config.

Konteks keputusan K98: replay 185 pasangan BUY->SELL bebas-look-ahead (ec diukur
saat ENTRY, tools/entry_cost_ab_replay.py --rule filter) menunjukkan dose-response
monoton (ec 0-1% PF 2,13 / 1-1,5% PF 1,93 / 1,5-2,5% PF 0,74 / 2,5-4% PF 0,51 /
>4% PF 0,46). Sweep split-waktu: T=1,5% argmax in-sample Sep (Σ+$5.072 vs −$1.971)
dan OOS Okt membaik (Σ−$988 vs −$2.804). Karena itu cap 1,1% diturunkan ke 0,6%
(⟺ ec <= 1,5%), tetap satu konstanta config supaya rollback = 1 angka + restart.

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
def test_config_has_impact_cap_0_6():
    """Nilai aktif = 0,6% (keputusan K98 14/10), reversible satu konstanta."""
    assert RegimeConfig().max_impact_pct == 0.6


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


# ═════════ efek perilaku pada batas 0,6% (K98) ═════════
def test_boundary_just_above_cap_blocked():
    """usd $1.000 di pool $80.000 → impact 0,625% > 0,6% → NOTE SKIP."""
    out = engine._apply_liq_gate(_ev(), 80_000.0, 5_000.0,
                                 trade_usd=1000.0,
                                 max_impact_pct=RegimeConfig().max_impact_pct)
    assert out.kind == "NOTE", out
    assert "price impact" in out.msg
    assert "cap 0.6%" in out.msg          # label log harus jujur (bukan "cap 1%")
    assert "K33/K98" in out.msg           # penanda aturan aktif


def test_boundary_just_below_cap_passes():
    """usd $1.000 di pool $85.000 → impact 0,588% <= 0,6% → lolos."""
    out = engine._apply_liq_gate(_ev(), 85_000.0, 5_000.0,
                                 trade_usd=1000.0,
                                 max_impact_pct=RegimeConfig().max_impact_pct)
    assert out.kind == "BUY", out


def test_cap_equivalent_to_ec_1_5():
    """Cap 0,6% <=> entry_cost (ec) <= 1,5% pada batas likuiditas acuan."""
    liq = 83_333.3333
    est = 1000.0 / (liq * 2) * 100
    ec = engine.estimate_cost_pct(1000.0, liq)
    assert abs(est - 0.6) < 5e-3, est
    assert abs(ec - 1.5) < 1e-2, ec
    assert abs(ec - (0.3 + 2 * est)) < 1e-9


def test_pool_83k_now_blocked_was_allowed_under_k33():
    """Inti K98: pool $83.000 (impact 0,602%) lolos di cap 1,1% tapi ditolak di 0,6%."""
    old = engine._apply_liq_gate(_ev(), 83_000.0, 5_000.0, trade_usd=1000.0,
                                 max_impact_pct=1.1)
    new = engine._apply_liq_gate(_ev(), 83_000.0, 5_000.0, trade_usd=1000.0,
                                 max_impact_pct=0.6)
    assert old.kind == "BUY", old
    assert new.kind == "NOTE", new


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
                                 max_impact_pct=0.6)
    assert out.kind == "NOTE" and "liquidity" in out.msg


def test_sell_untouched_with_new_cap():
    out = engine._apply_liq_gate(_ev("SELL"), 4_000.0, 20_000.0, trade_usd=1000.0,
                                 max_impact_pct=0.6)
    assert out.kind == "SELL"
