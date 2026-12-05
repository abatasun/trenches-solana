# -*- coding: utf-8 -*-
"""K54d regression — reparasi basis USD baris SELL legacy (pra-K54c).

Kontrak K80: usd SELL = CAPITAL($1000) × outcome_pct/100.
Baris pra-09/09 16:45 punya usd dari harga BAR → menyimpang (12 baris beda tanda).
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
from repair_usd_basis import CAPITAL, expected_usd, is_violation  # noqa: E402


class TestExpectedUsd:
    def test_positif(self):
        assert expected_usd(40.0) == pytest.approx(400.0)

    def test_negatif(self):
        assert expected_usd(-49.53) == pytest.approx(-495.30)

    def test_nol(self):
        assert expected_usd(0.0) == 0.0

    def test_100_persen(self):
        assert expected_usd(-100.0) == pytest.approx(-CAPITAL)

    def test_capital_override(self):
        assert expected_usd(10.0, 400.0) == pytest.approx(40.0)


class TestIsViolation:
    def test_kasus_fable_usd_basi(self):
        """pct live -49.53% tapi usd dari bar (-$200) → pelanggaran."""
        assert is_violation(-49.53, -200.0) is True

    def test_tanda_terbalik(self):
        """usd +556.28 padahal pct -1.79% (K13b vs bar) → pelanggaran."""
        assert is_violation(-1.79, 556.28) is True

    def test_kontrak_terpenuhi(self):
        assert is_violation(44.93, 449.33) is False

    def test_kontrak_terpenuhi_tepat(self):
        assert is_violation(40.0, 400.0) is False

    def test_toleransi_absolut_half_dollar(self):
        assert is_violation(40.0, 400.4) is False
        assert is_violation(40.0, 400.6) is True

    def test_pct_kecil_diabaikan(self):
        """|pct| <= 1% → di bawah toleransi K80, bukan pelanggaran."""
        assert is_violation(0.5, 50.0) is False

    def test_none_aman(self):
        assert is_violation(None, 10.0) is False
        assert is_violation(10.0, None) is False

    def test_capital_override(self):
        """Basis lot $400: -30.08% → -$120,32 (bukan -$300,80)."""
        assert is_violation(-30.08, -120.32, 400.0) is False
        assert is_violation(-30.08, -300.80, 400.0) is True
