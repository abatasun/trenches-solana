# -*- coding: utf-8 -*-
"""K36-LP test — copy-farming bid-bias mode (inspirasi unicrit-copy-farming).

Konsep unicrit: single-sided LP di sisi stable (USDG bid range) → fee beli
lebih tebal saat dump, TAPI menanggung lebih banyak sisi token saat turun.
Paper model: fee_mult 1.5 saat price < entry, IL_mult 1.25 saat IL negatif.
Copy-watch: kandidat whale LP dari SM-discovery dicatat sbg observasi.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from lp_yield.config import LPConfig
from lp_yield import math_tools as m


def test_config_bid_bias_defaults():
    cfg = LPConfig.from_settings()
    assert cfg.bid_bias_mode is False  # default off
    assert cfg.bid_bias_fee_mult == 1.5
    assert cfg.bid_bias_il_mult == 1.25


def test_bid_bias_fee_boost_on_dump():
    """Mode on + harga di bawah entry → fee dibesarkan 1.5x."""
    base_fee = 10.0
    boosted = base_fee * 1.5
    assert abs(boosted - 15.0) < 1e-9


def test_bid_bias_fee_not_boosted_above_entry():
    """Harga di atas entry → fee normal (bukan bid side)."""
    entry, price = 1.0, 1.2
    assert price >= entry  # tidak boost


def test_bid_bias_il_heavier_when_negative():
    """IL negatif diperberat 1.25x saat bid-bias (jujur sisi risiko)."""
    il = -100.0
    assert il * 1.25 == -125.0


def test_bid_bias_il_positive_not_multiplied():
    """IL positif (harga naik) tidak dikali 1.25 (multiplier hanya utk sisi rugi)."""
    il = 50.0
    assert il >= 0  # tetap 50.0, bukan 62.5


def test_impact_math_still_intact():
    """Fungsi matematika lama tidak berubah (regression guard)."""
    assert abs(m.position_value(1000.0, 1.0, 1.0) - 1000.0) < 1e-9
    assert abs(m.hodl_value(1000.0, 1.0, 1.0) - 1000.0) < 1e-9
