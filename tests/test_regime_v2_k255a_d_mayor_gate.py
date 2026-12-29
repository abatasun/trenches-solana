# -*- coding: utf-8 -*-
"""K255a test — gate D-mayor D_MIGRATED (mcap >= $100jt diblok).

Bukti bedah jurnal Desember: D mcap entry >= $100jt n=6 Σ -$885 = 100% rugi
D-lane Des (D<100jt n=115 Σ -$60 breakeven). Dua mine rugFDV: ZBeU8aub
-$474,71 (-94,9%) & 14HmzsV2 -$417,81 (-83,6% → mati ke mcap $2.931).
Keduanya lolos semua gate lain — pembeda satu-satunya = mcap absurd.
Split-waktu 27/11-20/12: mcap>=100jt n=4 Σ +$7 vs 21-29/12 n=2 Σ -$893.
Rollback: cfg.d_mayor_entry_disabled=False + restart (pola K128/K129/K239).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.base import Event


def _ev(kind="BUY", regime="D_MIGRATED", price=1.0):
    return Event(kind=kind, price=price, regime=regime, msg="t")


def test_k255a_blocks_mayor_buy():
    """ZBeU8aub mcap $895jt — BUY D mayor harus diblok (mine #1)."""
    out = engine._apply_d_mayor_gate(_ev(), mcap_usd=895_528_014.0, enabled=True)
    assert out.kind == "NOTE", out
    assert "mayor" in out.msg
    assert "SKIP entry" in out.msg


def test_k255a_blocks_100jt_buy():
    """14HmzsV2 mcap $8.0M* — jauh di atas threshold, diblok (mine #2)."""
    out = engine._apply_d_mayor_gate(_ev(), mcap_usd=8_016_008_977.0, enabled=True)
    assert out.kind == "NOTE", out


def test_k255a_allows_mikro_buy():
    """Mikro $63rb (DVQMnYGW) — lolos (churn D<100jt breakeven Σ-$60)."""
    out = engine._apply_d_mayor_gate(_ev(), mcap_usd=63_108.0, enabled=True)
    assert out.kind == "BUY", out


def test_k255a_boundary_100jt():
    """Tepat $100jt = mayor (>=), $99,9jt = mikro."""
    out_eq = engine._apply_d_mayor_gate(_ev(), mcap_usd=100_000_000.0, enabled=True)
    assert out_eq.kind == "NOTE"
    out_below = engine._apply_d_mayor_gate(_ev(), mcap_usd=99_999_999.0, enabled=True)
    assert out_below.kind == "BUY"


def test_k255a_failopen_mcap_none():
    """mcap None = fail-open (data belum ada — gate lain yang memutuskan)."""
    out = engine._apply_d_mayor_gate(_ev(), mcap_usd=None, enabled=True)
    assert out.kind == "BUY", out


def test_k255a_disabled_flag_lolos_semua():
    """Rollback: enabled=False -> tidak ada blok (pola K128/K239)."""
    assert engine._apply_d_mayor_gate(_ev(), mcap_usd=895e6,
                                      enabled=False).kind == "BUY"


def test_k255a_non_buy_tak_tersentuh():
    """SELL/NOTE/Regime lain tidak tersentuh gate."""
    assert engine._apply_d_mayor_gate(_ev(kind="SELL"), mcap_usd=895e6,
                                      enabled=True).kind == "SELL"
    assert engine._apply_d_mayor_gate(
        _ev(regime="B_MOMENTUM"), mcap_usd=895e6, enabled=True).kind != "NOTE"


def test_k255a_config_default_on():
    """Flag config default ON (keputusan operator K255a) + threshold $100jt."""
    from regime.config import RegimeConfig
    cfg = RegimeConfig()
    assert cfg.d_mayor_entry_disabled is True
    assert cfg.d_mayor_mcap_max_usd == 100_000_000.0
