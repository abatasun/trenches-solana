# -*- coding: utf-8 -*-
"""[K131 04/11] Trail tier per mcap entry — tes kontrak.

Latar: RYFT/STONK (lot $10.000, tier mcap >= $10M) exit trailing lane 10%
padahal TP tier +5% -> RR asimetris, dua loss terbesar 7 hari (net -$936/-$571).
Bukti keputusan = shadow exit FORWARD (TR8 lot-weighted +$1.861, 53/64; OOS
split tanda sama) — BUKAN counterfactual MFE (look-ahead, dilarang).

Kontrak:
  * trail_tier_pct_for(cfg, mcap, lane) -> pct | None (murni)
  * tier tidak pernah MELONGGARKAN (tier >= lane -> lane)
  * posisi ber-pin TIDAK ditimpa refresh_lane_trail (K-P3 hormati pin)
  * engine _k131_pin_tier_trail: pin saat mcap >= ambang, lepas-pin + trail
    lane saat mcap turun di bawah ambang (self-healing), no-op bila flag off
  * jalur bar B & D memakai e.trail_pct posisi (fallback lane)
"""
import os
import sys
from dataclasses import replace
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime.base import (ExitOnlyStrategy, OpenPosition, lane_trail_pct,  # noqa: E402
                         refresh_lane_trail)
from regime.config import RegimeConfig  # noqa: E402
from regime.money import trail_tier_pct_for  # noqa: E402
from regime.engine import _k131_pin_tier_trail  # noqa: E402
from regime.state import Bar4H  # noqa: E402

CFG = RegimeConfig()


class TestTrailTierPctFor:
    def test_tier_besar_dapat_trail_rapat(self):
        # mcap >= $10M -> 8% (di bawah lane 10%)
        assert trail_tier_pct_for(CFG, 35_225_866, 10.0) == 8.0
        assert trail_tier_pct_for(CFG, 16_604_010, 10.0) == 8.0

    def test_di_bawah_ambang_none(self):
        assert trail_tier_pct_for(CFG, 9_999_999, 10.0) is None
        assert trail_tier_pct_for(CFG, 100_000, 10.0) is None

    def test_mcap_tak_valid_none(self):
        assert trail_tier_pct_for(CFG, 0, 10.0) is None
        assert trail_tier_pct_for(CFG, None, 10.0) is None
        assert trail_tier_pct_for(CFG, "abc", 10.0) is None

    def test_flag_off_none(self):
        cfg = RegimeConfig(trail_tier_enabled=False)
        assert trail_tier_pct_for(cfg, 35_000_000, 10.0) is None

    def test_lane_none_none(self):
        # lane tanpa trailing (A_EARLY / EXIT_ONLY) -> tidak diubah K131
        assert trail_tier_pct_for(CFG, 35_000_000, None) is None

    def test_tier_tidak_melonggarkan(self):
        # tier pct >= lane -> pakai lane (K131 hanya merapatkan, bukan melonggarkan)
        cfg = RegimeConfig(trail_tier_pct=12.0)
        assert trail_tier_pct_for(cfg, 35_000_000, 10.0) == 10.0

    def test_batas_tepat_ambang(self):
        # >= ambang (off-by-one konsisten dgn sizing_tier: >=, bukan >)
        assert trail_tier_pct_for(CFG, 10_000_000, 10.0) == 8.0


class TestRefreshHormatiPin:
    def _pos(self, **kw):
        d = dict(price=1.0, ts=0.0, sl_px=0.8, trail_pct=0.08, trail_peak=1.5, bars=3)
        d.update(kw)
        return OpenPosition(**d)

    def test_pinned_tidak_ditimpa(self):
        pos = self._pos(tier_trail_pinned=True)
        assert refresh_lane_trail(CFG, pos, "D_MIGRATED") is False
        assert pos.trail_pct == 0.08  # tetap rapat

    def test_tanpa_pin_perilaku_k_p3_utuh(self):
        pos = self._pos(trail_pct=0.20)
        assert refresh_lane_trail(CFG, pos, "D_MIGRATED") is True
        assert pos.trail_pct == 0.08  # [sync TR8 25/11] lane D efektif 8%

    def test_pinned_dict_state_toleran(self):
        # state json lama: field absen -> getattr False -> K-P3 jalan (backward compat)
        pos = self._pos()
        assert pos.tier_trail_pinned is False


class TestK131PinTierTrail:
    def _st(self, mcap):
        return SimpleNamespace(mcap_usd=mcap)

    def _strat(self, pos, regime="D_MIGRATED"):
        s = SimpleNamespace(pos=pos, regime=regime)
        return s

    def test_pin_saat_tier_besar(self):
        pos = OpenPosition(price=1.0, ts=0.0, sl_px=0.8, trail_pct=0.10)
        _k131_pin_tier_trail(CFG, self._strat(pos), self._st(35_225_866), {"symbol": "RYFT"})
        assert pos.trail_pct == 0.08
        assert pos.tier_trail_pinned is True

    def test_noop_tier_kecil_tanpa_pin(self):
        pos = OpenPosition(price=1.0, ts=0.0, sl_px=0.8, trail_pct=0.10)
        _k131_pin_tier_trail(CFG, self._strat(pos), self._st(1_000_000), {"symbol": "x"})
        assert pos.trail_pct == 0.10
        assert pos.tier_trail_pinned is False

    def test_lepas_pin_bila_mcap_di_bawah_ambang(self):
        # posisi sempat ter-pin dgn mcap salah -> self-healing
        pos = OpenPosition(price=1.0, ts=0.0, sl_px=0.8, trail_pct=0.08,
                           tier_trail_pinned=True)
        _k131_pin_tier_trail(CFG, self._strat(pos), self._st(500_000), {"symbol": "x"})
        assert pos.tier_trail_pinned is False
        assert pos.trail_pct == 0.08  # [sync TR8 25/11] lane D efektif 8%

    def test_flag_off_noop(self):
        cfg = RegimeConfig(trail_tier_enabled=False)
        pos = OpenPosition(price=1.0, ts=0.0, sl_px=0.8, trail_pct=0.10)
        _k131_pin_tier_trail(cfg, self._strat(pos), self._st(35_000_000), {"symbol": "x"})
        assert pos.trail_pct == 0.10
        assert pos.tier_trail_pinned is False

    def test_lane_tanpa_trail_noop(self):
        pos = OpenPosition(price=1.0, ts=0.0, sl_px=0.8)
        _k131_pin_tier_trail(CFG, self._strat(pos, regime="A_EARLY"),
                             self._st(35_000_000), {"symbol": "x"})
        assert pos.tier_trail_pinned is False

    def test_tak_raisewalau_meta_aneh(self):
        pos = OpenPosition(price=1.0, ts=0.0, sl_px=0.8, trail_pct=0.10)
        _k131_pin_tier_trail(CFG, self._strat(pos), self._st(None), None)  # mcap None -> tidak pin
        assert pos.tier_trail_pinned is False


class TestJalurBarPakaiTrailPosisi:
    """K131 mekanik: pin dari K85/engine harus dipatuhi JALUR BAR juga (B)."""

    def _mom_strategy(self):
        from regime.strategies_bd import MomentumStrategy
        s = MomentumStrategy(CFG, "0xabc", "TST", 10000.0)
        s.regime = "B_MOMENTUM"
        s.pos = OpenPosition(price=1.0, ts=0.0, sl_px=0.85, tp_px=2.00,
                             trail_pct=0.08, trail_peak=1.0, bars=0, max_bars=84,
                             tier_trail_pinned=True)
        return s

    def test_b_trail_8pct_dari_posisi(self):
        s = self._mom_strategy()
        s.on_bar(Bar4H(0, 1.00, 1.30, 0.99, 1.25, 0.0))     # peak 1.30
        # trail 8% -> 1.196 ; bar low 1.15 menembus (dengan 10%: 1.17 -> tidak kena)
        ev = s.on_bar(Bar4H(14400, 1.26, 1.28, 1.15, 1.18, 0.0))
        assert ev is not None and ev.kind == "SELL"
        assert "trailing 8% dari peak" in ev.msg

    def test_b_tanpa_pin_tetap_10pct(self):
        s = self._mom_strategy()
        s.pos.tier_trail_pinned = False
        s.pos.trail_pct = 0.10
        s.on_bar(Bar4H(0, 1.00, 1.30, 0.99, 1.25, 0.0))
        # trail 10% -> 1.17 ; low 1.18 TIDAK menembus
        assert s.on_bar(Bar4H(14400, 1.26, 1.28, 1.18, 1.19, 0.0)) is None


class TestKonfigDefault:
    def test_default_aktif(self):
        assert CFG.trail_tier_enabled is True
        assert CFG.trail_tier_min_mcap == 10_000_000.0
        assert CFG.trail_tier_pct == 8.0
