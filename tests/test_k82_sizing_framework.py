# -*- coding: utf-8 -*-
"""K82 tests — sizing framework (max_open_positions gate)."""
import pytest
import sys, os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime.engine import _apply_max_open_gate, _K82_DEFAULT_CONFIG
from regime.base import Event
from regime.config import RegimeConfig


def _buy():
    return Event(kind="BUY", price=0.1, regime="C_POSTPUMP")


class TestK82MaxOpen:
    def test_under_limit_passes(self):
        ev = _apply_max_open_gate(_buy(), open_count=10, max_open=30)
        assert ev.kind == "BUY"

    def test_at_limit_blocks(self):
        ev = _apply_max_open_gate(_buy(), open_count=30, max_open=30)
        assert ev.kind == "NOTE"
        assert "max open" in ev.msg

    def test_over_limit_blocks(self):
        ev = _apply_max_open_gate(_buy(), open_count=45, max_open=30)
        assert ev.kind == "NOTE"

    def test_default_config_value_30(self):
        """Default max_open_positions = 30 (nilai TIDAK diubah — K82 framework saja)."""
        assert _K82_DEFAULT_CONFIG.max_open_positions == 30

    def test_sizing_mode_flat_default(self):
        assert _K82_DEFAULT_CONFIG.sizing_mode == "flat"

    def test_capital_unchanged(self):
        """capital_usd tetap $1.000 — K82 tidak mengubah perilaku."""
        assert _K82_DEFAULT_CONFIG.capital_usd == 1_000.0

    def test_sell_event_untouched(self):
        sell = Event(kind="SELL", price=0.1, regime="C_POSTPUMP")
        assert _apply_max_open_gate(sell, open_count=99, max_open=30).kind == "SELL"

    def test_config_has_sizing_params(self):
        c = RegimeConfig()
        assert hasattr(c, "max_open_positions")
        assert hasattr(c, "sizing_mode")
        assert hasattr(c, "sizing_min_capital")
