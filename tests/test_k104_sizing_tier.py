# -*- coding: utf-8 -*-
"""K104 tests — tier sizing + TP per mcap entry (23/10, keputusan operator).

Kontrak:
  * sizing_tier(cfg, mcap) -> (size, tp) | None (mcap < tier terkecil = tidak entry)
  * mcap kosong/0 -> tier TERKECIL (konservatif)
  * _k104_exit_usd: usd SELL = entry_usd posisi x outcome (fallback capital)
  * liq gate K33 menghitung impact dari usd tier (size kecil -> impact kecil)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime.money import sizing_tier
from regime.config import RegimeConfig
from regime.base import Event, OpenPosition
from regime.engine import _k104_exit_usd, _apply_liq_gate, _entry_usd_of

CFG = RegimeConfig()


class TestSizingTier:
    def test_below_smallest_is_none(self):
        # mcap $5k < ambang terkecil $10k -> TIDAK entry
        assert sizing_tier(CFG, 5_000) is None

    def test_at_smallest_boundary(self):
        # tepat $10k -> tier 1 (off-by-one: >= ambang, bukan >) [K142 04/11]
        assert sizing_tier(CFG, 10_000) == (50.0, 40.0)

    def test_buckets_user_scale(self):
        # patokan operator: >10k / >100k / >1M / >10M; TP 40/20/10/5
        # [K142 04/11] ladder sizing 10/100/1k/2k -> 50/100/500/1k (sim _k142_sizing_out.txt:
        # L2 ALL +$2.960 vs L1 +$685 — bucket kuat 1M-10M PF 1,88 / >=10M PF 1,83 tetap digaji;
        # bucket lemah PF<0,7 tetap kecil $50-100; worst-case exposure 60k -> 30k).
        assert sizing_tier(CFG, 99_999) == (50.0, 40.0)
        assert sizing_tier(CFG, 100_000) == (100.0, 20.0)
        assert sizing_tier(CFG, 999_999) == (100.0, 20.0)
        assert sizing_tier(CFG, 1_000_000) == (500.0, 10.0)
        assert sizing_tier(CFG, 9_999_999) == (500.0, 10.0)
        # [K226 04/12] bucket >=10M diratakan 1000 -> 500 (OOS 30d) — test ikut
        assert sizing_tier(CFG, 10_000_000) == (500.0, 5.0)
        assert sizing_tier(CFG, 500_000_000) == (500.0, 5.0)

    def test_unknown_mcap_conservative_smallest(self):
        # mcap 0/None/garbage -> tier terkecil, BUKAN crash / BUKAN tier besar
        assert sizing_tier(CFG, 0) == (50.0, 40.0)
        assert sizing_tier(CFG, None) == (50.0, 40.0)
        assert sizing_tier(CFG, "abc") == (50.0, 40.0)

    def test_unsorted_tiers_tolerated(self):
        cfg = RegimeConfig(sizing_tiers=(
            (1_000_000.0, 1000.0, 5.0),
            (10_000.0, 10.0, 30.0),
        ))
        assert sizing_tier(cfg, 50_000) == (10.0, 30.0)
        assert sizing_tier(cfg, 2_000_000) == (1000.0, 5.0)

    def test_empty_tiers_none(self):
        assert sizing_tier(RegimeConfig(sizing_tiers=()), 100_000) is None

    def test_disabled_flag_ignored_by_helper(self):
        # helper murni: flag off tidak mengubah hasil (gate di engine yang cek flag)
        cfg = RegimeConfig(sizing_tier_enabled=False)
        assert sizing_tier(cfg, 1_000_000) == (500.0, 10.0)


class TestExitUsdBasis:
    def _pos(self, **kw):
        return OpenPosition(price=0.001, ts=1.0, sl_px=0.0008, **kw)

    def test_sell_uses_entry_usd(self):
        ev = Event(kind="SELL", price=0.0015, outcome_pct=50.0, usd=0.0)
        assert _k104_exit_usd(ev, CFG, self._pos(entry_usd=100.0)) == 50.0

    def test_sell_fallback_capital(self):
        # posisi lama pra-K104: entry_usd 0 -> fallback capital $1.000
        ev = Event(kind="SELL", price=0.0015, outcome_pct=50.0, usd=0.0)
        assert _k104_exit_usd(ev, CFG, self._pos()) == 500.0

    def test_buy_returns_none(self):
        ev = Event(kind="BUY", price=0.001, usd=100.0)
        assert _k104_exit_usd(ev, CFG, self._pos(entry_usd=100.0)) is None

    def test_no_outcome_returns_none(self):
        ev = Event(kind="SELL", price=0.0015, outcome_pct=None, usd=0.0)
        assert _k104_exit_usd(ev, CFG, self._pos(entry_usd=100.0)) is None

    def test_dict_pos_source(self):
        # strategy_pos (dict hasil asdict) harus terbaca sama
        assert _entry_usd_of({"entry_usd": 100.0}) == 100.0
        assert _entry_usd_of({"price": 0.001}) == 0.0


class TestLiqGateTierUsd:
    def _buy(self, usd):
        ev = Event(kind="BUY", price=0.001, usd=usd, regime="D_MIGRATED")
        return ev

    def test_small_tier_passes_thin_pool(self):
        # $10 di pool $5k: impact 0.1% < cap 0.6% -> lolos (dulu $1.000 = 10% -> blok)
        ev = _apply_liq_gate(self._buy(10.0), 5_000.0, 5_000.0,
                             trade_usd=10.0, max_impact_pct=0.6)
        assert ev.kind == "BUY"

    def test_old_flat_blocked_same_pool(self):
        # bukti beda: $1.000 di pool yang sama tetap ditolak K33/K98
        ev = _apply_liq_gate(self._buy(1000.0), 5_000.0, 5_000.0,
                             trade_usd=1000.0, max_impact_pct=0.6)
        assert ev.kind == "NOTE"
        assert "impact" in ev.msg
