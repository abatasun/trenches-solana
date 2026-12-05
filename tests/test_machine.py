"""Pytest untuk PostPumpReclaimMachine — deterministic fixtures.

Aturan user: fixtures deterministik, no look-ahead, bukti PASS/FAIL.
"""
from __future__ import annotations

import pytest

from trenches.config import TrenchesConfig
from trenches.machine import (
    PostPumpReclaimMachine,
    MarketSnapshot,
    MachineState,
    EventKind,
)
from trenches.paper import PaperExecutor, CostModel
from trenches.backtest import replay

BASE = 1_700_000_000.0
STEP = 300.0


def mk(price: float, vol: float, liq: float = 50_000, holders: int | None = None) -> MarketSnapshot:
    global BASE
    s = MarketSnapshot(ts=BASE, price_usd=price, volume_usd=vol, liquidity_usd=liq, holders=holders)
    BASE += STEP
    return s


def reset_ts():
    global BASE
    BASE = 1_700_000_000.0


@pytest.fixture(autouse=True)
def _reset():
    reset_ts()
    yield


def build_machine(cfg: TrenchesConfig | None = None, token: str = "T1") -> PostPumpReclaimMachine:
    return PostPumpReclaimMachine(token, cfg or TrenchesConfig())


def healthy_pump_series() -> list[MarketSnapshot]:
    """Pump -> retrace -> absorb -> reclaim -> entry 1/2/3 -> TP1/TP2/TP3."""
    series = [
        mk(1.00, 8_000), mk(1.10, 9_000), mk(1.40, 30_000), mk(1.90, 35_000), mk(2.10, 40_000),  # pump
        mk(1.85, 25_000), mk(1.60, 18_000), mk(1.42, 12_000), mk(1.36, 9_000),                    # retrace -35%
        mk(1.38, 5_000), mk(1.37, 4_800), mk(1.39, 4_500), mk(1.38, 4_200), mk(1.40, 4_000),
        mk(1.41, 3_800), mk(1.39, 3_600), mk(1.40, 3_400),                                        # absorb (8 bars)
        mk(1.60, 10_000), mk(1.62, 10_500), mk(1.64, 11_000),                                      # reclaim (3 bars, vol reb)
        mk(2.15, 15_000),                                                                           # ENTRY_1
        mk(2.10, 12_000), mk(2.18, 13_000),                                                         # retest -> ENTRY_2
        mk(2.60, 20_000),                                                                           # new high -> ENTRY_3 (avg ~2.31)
        mk(3.30, 25_000),                                                                           # +42.8% -> TP1
        mk(4.20, 30_000),                                                                           # +81.8% -> TP2
        mk(5.90, 35_000),                                                                           # +155% -> TP3 -> EXITED
    ]
    return series


# ──────────────────────────────
# tests
# ──────────────────────────────
class TestTransitions:
    def test_qualify_gate_blocks_low_liquidity(self):
        m = build_machine()
        m.step(mk(1.00, 8_000, liq=1_000))  # liq < 5k
        assert m.state == MachineState.INIT

    def test_qualify_then_pump(self):
        m = build_machine()
        for s in [mk(1.00, 8_000), mk(1.10, 9_000), mk(2.10, 30_000)]:
            m.step(s)
        assert m.state == MachineState.PUMPED
        assert "WATCHING -> PUMPED" in m.metrics.transitions[-1]

    def test_pump_requires_volume(self):
        # price naik 2x tapi volume tidak naik -> tetap WATCHING
        m = build_machine()
        m.step(mk(1.00, 8_000))
        m.step(mk(2.10, 3_000))  # volume turun, bukan naik
        assert m.state == MachineState.WATCHING

    def test_retrace_then_absorb(self):
        m = build_machine()
        series = [
            mk(1.00, 8_000), mk(1.10, 9_000), mk(1.40, 30_000), mk(1.90, 35_000), mk(2.10, 40_000),
            mk(1.85, 25_000), mk(1.60, 18_000), mk(1.42, 12_000), mk(1.36, 9_000),
            mk(1.38, 5_000), mk(1.37, 4_800), mk(1.39, 4_500), mk(1.38, 4_200), mk(1.40, 4_000),
            mk(1.41, 3_800), mk(1.39, 3_600), mk(1.40, 3_400),
        ]
        for s in series:
            m.step(s)
        assert m.state == MachineState.ABSORBED

    def test_reclaim_to_entry(self):
        m = build_machine()
        for s in healthy_pump_series()[:21]:  # sampai reclaim + entry 1
            m.step(s)
        # reclaim terjadi: 1.60 >= baseline 1.00
        assert m.state == MachineState.RECLAIMED or m.state == MachineState.ACTIVE
        assert len(m._entries) >= 1

    def test_full_cycle_entries_1_2_3(self):
        m = build_machine()
        for s in healthy_pump_series()[:24]:
            m.step(s)
        assert m.state == MachineState.ACTIVE
        assert len(m._entries) == 3


class TestDeath:
    def test_death_spiral_no_entry(self):
        m = build_machine()
        series = [
            mk(1.00, 20_000), mk(1.20, 22_000), mk(1.60, 45_000), mk(2.00, 50_000),
            mk(1.80, 15_000), mk(1.50, 12_000), mk(1.20, 9_000), mk(0.90, 7_000), mk(0.60, 6_000), mk(0.40, 5_000),
        ]
        for s in series:
            m.step(s)
        assert m.state == MachineState.DEAD
        assert len(m._entries) == 0

    def test_liquidity_gone_dead(self):
        m = build_machine()
        for s in [mk(1.00, 8_000), mk(1.10, 9_000), mk(1.40, 30_000)]:
            m.step(s)
        m.step(mk(1.45, 10_000, liq=500))  # liquidity < 3k
        assert m.state == MachineState.DEAD


class TestDistribution:
    """Type-2 dip (playbook): volume tinggi + repeated rejection -> DISTRIBUTING, no entry."""

    def test_distribution_after_pump_skips_entry(self):
        from trenches.scenarios import s10_distribution_after_pump
        cfg = TrenchesConfig()
        m = build_machine(cfg)
        events = []
        for s in s10_distribution_after_pump():
            events += m.step(s)
        assert m.state == MachineState.DISTRIBUTING
        assert len(m._entries) == 0  # tidak pernah entry
        assert any("distribution" in t.lower() for t in m.metrics.transitions)

    def test_distribution_needs_reject_bars(self):
        """Butuh absorb_bars no-new-low + dist_reject_bars bar volume tinggi -> DISTRIBUTING."""
        cfg = TrenchesConfig.from_settings(dist_reject_bars=2)
        m = build_machine(cfg)
        series = [
            mk(1.00, 8_000), mk(1.10, 9_000), mk(1.40, 30_000), mk(1.90, 35_000), mk(2.10, 40_000),
            mk(1.85, 32_000), mk(1.60, 28_000), mk(1.42, 25_000), mk(1.36, 22_000),
            # no-new-low, volume tinggi terus (8 bar -> absorb_bars)
            mk(1.38, 26_000), mk(1.37, 25_000), mk(1.39, 24_000),
            mk(1.38, 23_000), mk(1.40, 22_000), mk(1.41, 22_000),
            mk(1.39, 22_000), mk(1.40, 22_000),
        ]
        for s in series:
            m.step(s)
        # 8 bar no-new-low volume tinggi -> dist_bars=1 (belum cukup reject=2)
        assert m.state == MachineState.RETRACING
        m.step(mk(1.39, 21_000))  # reject bar 2
        assert m.state == MachineState.DISTRIBUTING

    def test_healthy_pullback_not_distribution(self):
        """Pullback sehat (volume kontrak) TETAP masuk ABSORBED, bukan DISTRIBUTING."""
        m = build_machine()
        series = [
            mk(1.00, 8_000), mk(1.10, 9_000), mk(1.40, 30_000), mk(1.90, 35_000), mk(2.10, 40_000),
            mk(1.85, 25_000), mk(1.60, 18_000), mk(1.42, 12_000), mk(1.36, 9_000),
            mk(1.38, 5_000), mk(1.37, 4_800), mk(1.39, 4_500), mk(1.38, 4_200), mk(1.40, 4_000),
            mk(1.41, 3_800), mk(1.39, 3_600), mk(1.40, 3_400),
        ]
        for s in series:
            m.step(s)
        assert m.state == MachineState.ABSORBED


class TestRiskChecklist:
    """Playbook bab 15: entry ditolak kalau checklist gagal."""

    def _healthy(self):
        return [
            mk(1.00, 8_000), mk(1.10, 9_000), mk(1.40, 30_000), mk(1.90, 35_000), mk(2.10, 40_000),
            mk(1.85, 25_000), mk(1.60, 18_000), mk(1.42, 12_000), mk(1.36, 9_000),
            mk(1.38, 5_000), mk(1.37, 4_800), mk(1.39, 4_500), mk(1.38, 4_200), mk(1.40, 4_000),
            mk(1.41, 3_800), mk(1.39, 3_600), mk(1.40, 3_400),
            mk(1.60, 10_000), mk(1.62, 10_500), mk(1.64, 11_000),
        ]

    def test_healthy_passes_checklist(self):
        cfg = TrenchesConfig.from_settings(min_checklist_score=2)
        m = build_machine(cfg)
        for s in self._healthy():
            m.step(s)
        m.step(mk(2.15, 15_000))  # reclaim konfirmasi -> entry
        assert m.state == MachineState.ACTIVE
        assert len(m._entries) == 1

    def test_low_liquidity_fails_checklist(self):
        """Liquidity di bawah ambang + threshold ketat -> checklist gagal -> TIDAK entry.

        Pakai liq=4000: di atas dead_liquidity (3000, agar bukan DEATH spiral)
        tapi di bawah min_liquidity (5000) -> item checklist liquidity gagal.
        min_checklist_score=4 -> butuh SEMUA item, sehingga liq tipis memblokir.
        """
        cfg = TrenchesConfig.from_settings(min_checklist_score=4)
        m = build_machine(cfg)
        for s in self._healthy():
            m.step(s)
        # dua bar reclaim ber-liquidity tipis -> RECLAIMED -> entry ditolak checklist
        last_ts = m._snapshots[-1].ts
        m.step(MarketSnapshot(ts=last_ts + 300, price_usd=2.15, volume_usd=15_000, liquidity_usd=4_000))
        m.step(MarketSnapshot(ts=last_ts + 600, price_usd=2.18, volume_usd=15_000, liquidity_usd=4_000))
        assert len(m._entries) == 0
        assert any("risk filter" in t.lower() for t in m.metrics.transitions)

    def test_high_checklist_threshold_blocks(self):
        """min_checklist_score tinggi (4) -> entry butuh semua item lolos."""
        cfg = TrenchesConfig.from_settings(min_checklist_score=4)
        m = build_machine(cfg)
        for s in self._healthy():
            m.step(s)
        m.step(mk(2.15, 15_000))
        # healthy fixture biasanya score 4/4 — cek entry tetap jalan
        assert m.state == MachineState.ACTIVE
        assert len(m._entries) == 1


class TestWalletLayer:
    """Playbook bab 9-10 + @bandosei wallet tracking: hard gate kalau data tersedia."""

    def _healthy(self):
        return [
            mk(1.00, 8_000), mk(1.10, 9_000), mk(1.40, 30_000), mk(1.90, 35_000), mk(2.10, 40_000),
            mk(1.85, 25_000), mk(1.60, 18_000), mk(1.42, 12_000), mk(1.36, 9_000),
            mk(1.38, 5_000), mk(1.37, 4_800), mk(1.39, 4_500), mk(1.38, 4_200), mk(1.40, 4_000),
            mk(1.41, 3_800), mk(1.39, 3_600), mk(1.40, 3_400),
            mk(1.60, 10_000), mk(1.62, 10_500), mk(1.64, 11_000),
        ]

    def test_wallet_data_none_not_blocked(self):
        """Tanpa data wallet (holders=None) -> gate dilewati, entry tetap jalan."""
        cfg = TrenchesConfig.from_settings(min_checklist_score=2)
        m = build_machine(cfg)
        for s in self._healthy():
            m.step(s)
        m.step(mk(2.15, 15_000))  # holders=None default
        assert m.state == MachineState.ACTIVE
        assert len(m._entries) == 1

    def test_low_holders_blocked(self):
        """Data wallet tersedia & holders < min -> HARD BLOCK (tidak entry)."""
        cfg = TrenchesConfig.from_settings(min_checklist_score=2)
        m = build_machine(cfg)
        for s in self._healthy():
            m.step(s)
        # reclaim bar dengan holders rendah
        last_ts = m._snapshots[-1].ts
        m.step(MarketSnapshot(ts=last_ts + 300, price_usd=2.15, volume_usd=15_000,
                              liquidity_usd=50_000, holders=12, top10_concentration=60.0))
        m.step(MarketSnapshot(ts=last_ts + 600, price_usd=2.18, volume_usd=15_000,
                              liquidity_usd=50_000, holders=12, top10_concentration=60.0))
        assert len(m._entries) == 0
        assert any("wallet=True" in t for t in m.metrics.transitions)

    def test_high_concentration_blocked(self):
        """top-10 concentration > 50% -> HARD BLOCK."""
        cfg = TrenchesConfig.from_settings(min_checklist_score=2)
        m = build_machine(cfg)
        for s in self._healthy():
            m.step(s)
        last_ts = m._snapshots[-1].ts
        m.step(MarketSnapshot(ts=last_ts + 300, price_usd=2.15, volume_usd=15_000,
                              liquidity_usd=50_000, holders=200, top10_concentration=88.0))
        m.step(MarketSnapshot(ts=last_ts + 600, price_usd=2.18, volume_usd=15_000,
                              liquidity_usd=50_000, holders=200, top10_concentration=88.0))
        assert len(m._entries) == 0
        assert any("wallet=True" in t for t in m.metrics.transitions)

    def test_good_wallet_not_blocked(self):
        """holders cukup + konsentrasi rendah -> entry jalan."""
        cfg = TrenchesConfig.from_settings(min_checklist_score=2)
        m = build_machine(cfg)
        for s in self._healthy():
            m.step(s)
        last_ts = m._snapshots[-1].ts
        m.step(MarketSnapshot(ts=last_ts + 300, price_usd=2.15, volume_usd=15_000,
                              liquidity_usd=50_000, holders=500, top10_concentration=22.0))
        m.step(MarketSnapshot(ts=last_ts + 600, price_usd=2.18, volume_usd=15_000,
                              liquidity_usd=50_000, holders=500, top10_concentration=22.0))
        assert m.state == MachineState.ACTIVE
        assert len(m._entries) == 1

    def test_holder_collapse_dead(self):
        """Holders turun drastis dari peak saat retrace -> DEAD (bukan dip sehat)."""
        cfg = TrenchesConfig.from_settings(max_holder_drop_pct=25.0)
        m = build_machine(cfg)
        series = [
            mk(1.00, 8_000, holders=100), mk(1.10, 9_000, holders=110),
            mk(1.40, 30_000, holders=180), mk(1.90, 35_000, holders=250), mk(2.10, 40_000, holders=300),
            # retrace dengan holders turun drastis (300 -> 150 = -50%)
            mk(1.85, 25_000, holders=200), mk(1.60, 18_000, holders=160), mk(1.42, 12_000, holders=150),
        ]
        for s in series:
            m.step(s)
        assert m.state == MachineState.DEAD
        assert any("holders" in t.lower() for t in m.metrics.transitions)

    def test_holder_stable_not_dead(self):
        """Holders stabil saat retrace -> bukan DEAD (tetap lanjut)."""
        cfg = TrenchesConfig.from_settings(max_holder_drop_pct=25.0)
        m = build_machine(cfg)
        series = [
            mk(1.00, 8_000, holders=100), mk(1.10, 9_000, holders=110),
            mk(1.40, 30_000, holders=180), mk(1.90, 35_000, holders=250), mk(2.10, 40_000, holders=300),
            # retrace tapi holders stabil (300 -> 280 = -7%)
            mk(1.85, 25_000, holders=290), mk(1.60, 18_000, holders=285), mk(1.42, 12_000, holders=280),
        ]
        for s in series:
            m.step(s)
        assert m.state != MachineState.DEAD
        assert m.state == MachineState.RETRACING or m.state == MachineState.PUMPED


class TestGmgnSecurity:
    """GMGN hard-stop: honeypot/rug/sell_tax/top10 -> entry diblokir."""

    def _healthy(self):
        return [
            mk(1.00, 8_000), mk(1.10, 9_000), mk(1.40, 30_000), mk(1.90, 35_000), mk(2.10, 40_000),
            mk(1.85, 25_000), mk(1.60, 18_000), mk(1.42, 12_000), mk(1.36, 9_000),
            mk(1.38, 5_000), mk(1.37, 4_800), mk(1.39, 4_500), mk(1.38, 4_200), mk(1.40, 4_000),
            mk(1.41, 3_800), mk(1.39, 3_600), mk(1.40, 3_400),
            mk(1.60, 10_000), mk(1.62, 10_500), mk(1.64, 11_000),
        ]

    def test_no_gmgn_data_not_blocked(self):
        """Tanpa data gmgn (None) -> gate dilewati, entry jalan."""
        cfg = TrenchesConfig()
        m = build_machine(cfg)
        for s in self._healthy():
            m.step(s)
        m.step(mk(2.15, 15_000))  # gmgn_security=None default
        assert m.state == MachineState.ACTIVE
        assert len(m._entries) == 1

    def test_honeypot_blocked(self):
        cfg = TrenchesConfig()
        m = build_machine(cfg)
        for s in self._healthy():
            m.step(s)
        last_ts = m._snapshots[-1].ts
        g = {"is_honeypot": True}
        m.step(MarketSnapshot(ts=last_ts + 300, price_usd=2.15, volume_usd=15_000,
                              liquidity_usd=50_000, gmgn_security=g))
        m.step(MarketSnapshot(ts=last_ts + 600, price_usd=2.18, volume_usd=15_000,
                              liquidity_usd=50_000, gmgn_security=g))
        assert len(m._entries) == 0
        assert any("gmgn=True" in t for t in m.metrics.transitions)

    def test_high_rug_ratio_blocked(self):
        cfg = TrenchesConfig()
        m = build_machine(cfg)
        for s in self._healthy():
            m.step(s)
        last_ts = m._snapshots[-1].ts
        g = {"rug_ratio": 0.45}  # > 0.3
        m.step(MarketSnapshot(ts=last_ts + 300, price_usd=2.15, volume_usd=15_000,
                              liquidity_usd=50_000, gmgn_security=g))
        m.step(MarketSnapshot(ts=last_ts + 600, price_usd=2.18, volume_usd=15_000,
                              liquidity_usd=50_000, gmgn_security=g))
        assert len(m._entries) == 0
        assert any("gmgn=True" in t for t in m.metrics.transitions)

    def test_clean_security_not_blocked(self):
        """Security bersih (rug kecil, renounced) -> entry jalan."""
        cfg = TrenchesConfig()
        m = build_machine(cfg)
        for s in self._healthy():
            m.step(s)
        last_ts = m._snapshots[-1].ts
        g = {"rug_ratio": 0.05, "sell_tax": 0.01, "top10_holder_rate": 0.3,
             "renounced_mint": True, "renounced_freeze": True,
             "smart_degen_count": 3, "bundler_rate": 0.1, "rat_trader_rate": 0.2}
        m.step(MarketSnapshot(ts=last_ts + 300, price_usd=2.15, volume_usd=15_000,
                              liquidity_usd=50_000, gmgn_security=g))
        m.step(MarketSnapshot(ts=last_ts + 600, price_usd=2.18, volume_usd=15_000,
                              liquidity_usd=50_000, gmgn_security=g))
        assert m.state == MachineState.ACTIVE
        assert len(m._entries) == 1


class TestRisk:
    def test_tp_fires_once_per_tier(self):
        m = build_machine()
        events = []
        for s in healthy_pump_series()[:26]:  # sampai TP2 (bar 25 = 4.20)
            events += m.step(s)
        buys = [e for e in events if e.kind == EventKind.BUY_TRANCHE]
        tps = [e for e in events if e.kind == EventKind.SELL_TP]
        assert len(buys) == 3
        assert len(tps) == 2  # TP1 + TP2 (TP3 di bar berikutnya: 5.90)

    def test_tp3_exits(self):
        m = build_machine()
        events = []
        for s in healthy_pump_series():
            events += m.step(s)
        assert m.state == MachineState.EXITED
        tps = [e for e in events if e.kind == EventKind.SELL_TP]
        assert len(tps) == 3

    def test_sl_loop_guard(self):
        # masuk posisi, lalu harga jatuh -40%: SL fire SEKALI
        cfg = TrenchesConfig.from_settings()
        m = build_machine(cfg)
        series = healthy_pump_series()[:24]  # sampe ACTIVE (3 entries)
        for s in series:
            m.step(s)
        assert m.state == MachineState.ACTIVE
        # crash: avg entry ~1.61, -40% = ~0.97
        for p in [1.50, 1.30, 1.10, 0.95, 0.90, 0.85]:
            m.step(mk(p, 15_000))
        assert m.state == MachineState.EXITED
        assert m._sl_triggered is True

    def test_time_stop(self):
        cfg = TrenchesConfig.from_settings(max_holding_polls=5)
        m = build_machine(cfg)
        series = healthy_pump_series()[:24]
        for s in series:
            m.step(s)
        assert m.state == MachineState.ACTIVE
        # harga sideways selama 10 bars -> time stop
        for _ in range(10):
            m.step(mk(1.62, 5_000))
        assert m.state == MachineState.EXITED
        assert m._time_stop_triggered is True


class TestStressExit:
    """Loop guards di bawah chop — TP/SL fire sekali, bukan tiap bar."""

    def test_chop_tp_zone_fires_once(self):
        from trenches.scenarios import s7_chop_tp_zone
        cfg = TrenchesConfig()
        m = build_machine(cfg)
        events = []
        for s in s7_chop_tp_zone():
            events += m.step(s)
        tps = [e for e in events if e.kind == EventKind.SELL_TP]
        assert len(tps) == 1  # TP1 sekali, sisanya chop gak nge-fire ulang

    def test_chop_sl_zone_fires_once(self):
        from trenches.scenarios import s8_chop_sl_zone
        cfg = TrenchesConfig()
        m = build_machine(cfg)
        events = []
        for s in s8_chop_sl_zone():
            events += m.step(s)
        sls = [e for e in events if e.kind == EventKind.SELL_SL]
        assert len(sls) == 1  # SL sekali, lalu EXITED
        assert m.state == MachineState.EXITED

    def test_tp2_then_crash_sl_remaining(self):
        from trenches.scenarios import s9_tp2_then_crash
        cfg = TrenchesConfig()
        m = build_machine(cfg)
        events = []
        for s in s9_tp2_then_crash():
            events += m.step(s)
        tps = [e for e in events if e.kind == EventKind.SELL_TP]
        sls = [e for e in events if e.kind == EventKind.SELL_SL]
        assert len(tps) == 2     # TP1 + TP2
        assert len(sls) == 1     # SL sisa posisi
        assert m.state == MachineState.EXITED


class TestPaper:
    def test_cost_model_roundtrip(self):
        cost = CostModel()
        units, gross = cost.buy_units(100.0, 1.00)
        usd_net, _ = cost.sell_usd(units, 1.00)
        # round-trip harus rugi karena fee + slippage + gas
        assert usd_net < 100.0

    def test_replay_pump_reclaim_profitable(self):
        from trenches_cli import synthetic_pump_reclaim_fixture
        cfg = TrenchesConfig.from_settings(capital_usd=1_000.0)
        res = replay("FIX", synthetic_pump_reclaim_fixture(), cfg)
        assert res.paper["realized_pnl_usd"] > 0
        assert res.final_state == "EXITED"

    def test_replay_death_no_trade(self):
        from trenches_cli import synthetic_death_fixture
        cfg = TrenchesConfig.from_settings(capital_usd=1_000.0)
        res = replay("FIX2", synthetic_death_fixture(), cfg)
        assert res.paper["trade_count"] == 0
        assert res.final_state == "DEAD"

    def test_no_lookahead_state_is_causal(self):
        """State pada step k hanya bergantung pada snapshot <= k.

        Bukti: jalankan sampai bar 18 (belum ada reclaim bar kedua),
        harusnya BELUM masuk RECLAIMED — reclaim butuh 3 konfirmasi.
        """
        series = healthy_pump_series()
        m = build_machine()
        for s in series[:18]:  # 1 bar reclaim (1.60) dari 3 yang dibutuhkan
            m.step(s)
        # belum 3 bar reclaim -> belum RECLAIMED
        assert m.state != MachineState.RECLAIMED
        assert m.state == MachineState.ABSORBED