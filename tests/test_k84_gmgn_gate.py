# -*- coding: utf-8 -*-
"""K84 tests — GMGN security gate (playbook risk filter #3/#5)."""
import pytest
import sys, os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime.base import Event


class _Sec:
    """Mock GmgnSecurity."""
    def __init__(self, **kw):
        self.is_honeypot = kw.get('is_honeypot')
        self.rug_ratio = kw.get('rug_ratio')
        self.sell_tax = kw.get('sell_tax')
        self.top10_holder_rate = kw.get('top10_holder_rate')
        self.bundler_rate = kw.get('bundler_rate')
        self.raw = {}


def _buy():
    return Event(kind="BUY", price=0.1, regime="C_POSTPUMP")


class TestK84GmgnGate:
    def _gate(self, sec, monkeypatch):
        from regime import engine
        monkeypatch.setattr(engine, "_gmgn_security_cached", lambda tf, chain="robinhood": sec)
        ev = _buy()
        return engine._apply_gmgn_security_gate(ev, "0xabc", "0x" + "a" * 40)

    def test_clean_token_passes(self, monkeypatch):
        sec = _Sec(is_honeypot=False, rug_ratio=0.05, top10_holder_rate=0.3,
                   bundler_rate=0.1, sell_tax=0.0)
        out = self._gate(sec, monkeypatch)
        assert out.kind == "BUY"

    def test_honeypot_blocks(self, monkeypatch):
        out = self._gate(_Sec(is_honeypot=True), monkeypatch)
        assert out.kind == "NOTE"
        assert "honeypot" in out.msg

    def test_top10_concentration_blocks(self, monkeypatch):
        """Playbook #3: top-10 > 60% = discard."""
        out = self._gate(_Sec(top10_holder_rate=0.75), monkeypatch)
        assert out.kind == "NOTE"
        assert "top10" in out.msg

    def test_bundler_blocks(self, monkeypatch):
        """Playbook #5: bundled supply mencurigakan."""
        out = self._gate(_Sec(bundler_rate=0.5), monkeypatch)
        assert out.kind == "NOTE"
        assert "bundler" in out.msg

    def test_rug_ratio_blocks(self, monkeypatch):
        out = self._gate(_Sec(rug_ratio=0.5), monkeypatch)
        assert out.kind == "NOTE"
        assert "rug_ratio" in out.msg

    def test_sell_tax_blocks(self, monkeypatch):
        out = self._gate(_Sec(sell_tax=0.15), monkeypatch)
        assert out.kind == "NOTE"
        assert "sell_tax" in out.msg

    def test_none_data_fails_open(self, monkeypatch):
        """GMGN tidak tersedia → gate lewati (fail-open)."""
        out = self._gate(_Sec(), monkeypatch)  # semua None
        assert out.kind == "BUY"

    def test_no_data_passes(self, monkeypatch):
        from regime import engine
        monkeypatch.setattr(engine, "_gmgn_security_cached", lambda tf, chain="robinhood": None)
        out = engine._apply_gmgn_security_gate(_buy(), "0xabc", "0x" + "a" * 40)
        assert out.kind == "BUY"

    def test_sell_event_untouched(self, monkeypatch):
        from regime import engine
        monkeypatch.setattr(engine, "_gmgn_security_cached", lambda tf, chain="robinhood": _Sec(is_honeypot=True))
        sell = Event(kind="SELL", price=0.1, regime="C_POSTPUMP")
        out = engine._apply_gmgn_security_gate(sell, "0xabc", "0x" + "a" * 40)
        assert out.kind == "SELL"
