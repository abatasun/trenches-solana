"""Tests LP Yield Bot — pure math + state round-trip + tick logic (deterministik)."""
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lp_yield.config import LPConfig
from lp_yield.math_tools import (
    position_value, hodl_value, impermanent_loss, fee_share,
    needs_rebalance, rebalance_cost)
from lp_yield.state import LPState, LPPosition, load_state, save_state
from lp_yield.runner import tick


# ── math ──

def test_position_value_at_entry_equals_capital():
    assert position_value(1000.0, 2.0, 2.0) == pytest.approx(1000.0)


def test_il_symmetric_for_equal_multiplicative_moves():
    # IL simetris utk pergerakan multiplikatif sama (x2 vs /2): V_lp = X*sqrt(r), IL = hodl - V
    # r=0.5: hodl=500+250=750? entry 2→1: hodl = 500+500*1 = 1000? Cek: hodl(1000,2,1)=500+250*1=750
    v_down = position_value(1000.0, 2.0, 1.0)
    v_up = position_value(1000.0, 2.0, 4.0)  # /2 lalu x2 → sama rasio sqrt
    # sqrt(0.5)=0.7071, sqrt(2)=1.4142 → v_up = 2 * v_down
    assert v_up == pytest.approx(2 * v_down)
    # dan IL keduanya positif (LP <= HODL di kedua arah)
    assert impermanent_loss(1000.0, 2.0, 1.0) > 0
    assert impermanent_loss(1000.0, 2.0, 4.0) > 0


def test_il_positive_when_price_moves():
    # Price bergerak → LP selalu kalah vs HODL (IL >= 0)
    for px in (1.0, 1.5, 3.0, 4.0):
        assert impermanent_loss(1000.0, 2.0, px) >= -1e-9


def test_il_zero_at_entry():
    assert impermanent_loss(1000.0, 2.0, 2.0) == pytest.approx(0.0)


def test_hodl_value_uses_half_stable_half_token():
    # 1000 @ entry 2.0 → 500 USDC + 250 NET. Di price 3: 500 + 750 = 1250
    assert hodl_value(1000.0, 2.0, 3.0) == pytest.approx(1250.0)


def test_fee_share_proportional_to_capital_share():
    # capital $1k di pool liq $1M → share ~0.0999%; fee pool $50k*1.5%=$750; capture 30% → $225*share
    cfg_share = 1000.0 / (1_000_000.0 + 1000.0)
    expect = 50_000.0 * 0.015 * 0.30 * cfg_share
    assert fee_share(1000.0, 1_000_000.0, 50_000.0, 0.015, 0.30, 24.0) == pytest.approx(expect)


def test_fee_share_zero_on_bad_input():
    assert fee_share(0, 1_000_000, 50_000, 0.015, 0.3, 24) == 0.0
    assert fee_share(1000, 0, 50_000, 0.015, 0.3, 24) == 0.0


def test_needs_rebalance_threshold():
    assert needs_rebalance(2.0, 2.5, 20.0) is True    # +25%
    assert needs_rebalance(2.0, 1.5, 20.0) is True    # -25%
    assert needs_rebalance(2.0, 2.1, 20.0) is False   # +5%
    assert needs_rebalance(0.0, 2.0, 20.0) is False   # invalid entry


def test_rebalance_cost():
    assert rebalance_cost(1000.0, 0.30) == pytest.approx(3.0)


# ── state round-trip ──

def test_state_round_trip(tmp_path):
    p = tmp_path / "state.json"
    st = LPState(capital_usdc=400.0,
                 position=LPPosition(usdc_in=600.0, token_net=100.0,
                                     token_usdg=300.0, entry_price_net_usd=2.0),
                 peak_equity_usd=1050.0, started_ts=1.0, rebalance_count=2,
                 fee_accrued_usd=12.5, il_accrued_usd=-3.5)
    save_state(st, p)
    st2 = load_state(p)
    assert st2.capital_usdc == 400.0
    assert st2.position.usdc_in == 600.0
    assert st2.position.entry_price_net_usd == 2.0
    assert st2.rebalance_count == 2
    assert st2.fee_accrued_usd == 12.5
    assert st2.il_accrued_usd == -3.5


def test_state_load_missing_returns_default(tmp_path):
    st = load_state(tmp_path / "nope.json")
    assert st.capital_usdc == 6000.0
    assert st.position.usdc_in == 0.0


# ── tick logic ──

def _cfg(**kw):
    return LPConfig.from_settings(**kw)


def test_tick_first_run_deposits(tmp_path):
    cfg = _cfg()
    st = LPState()
    snap = {"ts": 1000.0, "price_net_usd": 2.0, "volume_24h": 3_000_000.0,
            "liquidity_usd": 1_000_000.0}
    st, row = tick(st, snap, cfg)
    assert row["kind"] == "DEPOSIT"
    assert st.position.usdc_in == cfg.capital_usd  # 6.000 (config default)
    assert st.position.entry_price_net_usd == 2.0
    assert st.capital_usdc == 0.0


def test_tick_accrues_fee_and_il(tmp_path):
    cfg = _cfg()
    st = LPState()
    snap0 = {"ts": 1000.0, "price_net_usd": 2.0, "volume_24h": 3_000_000.0,
             "liquidity_usd": 1_000_000.0}
    st, _ = tick(st, snap0, cfg)
    # tick kedua: harga naik 10% (dalam range), volume sama
    snap1 = {"ts": snap0["ts"] + cfg.interval_s, "price_net_usd": 2.2,
             "volume_24h": 3_000_000.0, "liquidity_usd": 1_000_000.0}
    st, row = tick(st, snap1, cfg)
    assert row["kind"] == "TICK"
    assert row["fee_period"] > 0
    assert row["il_period"] > 0          # harga bergerak → IL bertambah
    assert row["equity"] > 0
    assert "rebalance" not in (row["msg"] or "")


def test_tick_rebalances_when_out_of_range(tmp_path):
    cfg = _cfg()
    st = LPState()
    snap0 = {"ts": 1000.0, "price_net_usd": 2.0, "volume_24h": 3_000_000.0,
             "liquidity_usd": 1_000_000.0}
    st, _ = tick(st, snap0, cfg)
    # harga +30% → keluar range ±20%
    snap1 = {"ts": snap0["ts"] + cfg.interval_s, "price_net_usd": 2.6,
             "volume_24h": 3_000_000.0, "liquidity_usd": 1_000_000.0}
    st, row = tick(st, snap1, cfg)
    assert "rebalance" in row["msg"]
    assert st.position.entry_price_net_usd == 2.6
    assert st.rebalance_count == 1


def test_tick_skip_when_state_fresh_parallel_process(tmp_path):
    # Guard anti double-tick: tick terakhir sudah diproses < interval/2 lalu
    # (last_tick_ts) → tick kedua HARUS skip tanpa mengubah state (fee/IL
    # tidak dobel). Round-trip save/load seperti alur produksi.
    p = tmp_path / "state.json"
    cfg = _cfg()
    st = LPState()
    snap0 = {"ts": 1000.0, "price_net_usd": 2.0, "volume_24h": 3_000_000.0,
             "liquidity_usd": 1_000_000.0}
    st, _ = tick(st, snap0, cfg)
    save_state(st, p)
    st = load_state(p)
    fee_before = st.fee_accrued_usd
    il_before = st.il_accrued_usd
    # proses "paralel" tick lagi hanya 60 detik kemudian
    snap_dup = {"ts": snap0["ts"] + 60.0, "price_net_usd": 2.0,
                "volume_24h": 3_000_000.0, "liquidity_usd": 1_000_000.0}
    st2, row = tick(st, snap_dup, cfg)
    assert row["kind"] == "SKIP"
    assert "skip" in (row["msg"] or "")
    assert st2.fee_accrued_usd == pytest.approx(fee_before)   # tidak dobel
    assert st2.il_accrued_usd == pytest.approx(il_before)
    # tick normal setelah interval penuh tetap jalan
    save_state(st2, p)
    st2 = load_state(p)
    snap_next = {"ts": snap0["ts"] + cfg.interval_s, "price_net_usd": 2.0,
                 "volume_24h": 3_000_000.0, "liquidity_usd": 1_000_000.0}
    st3, row2 = tick(st2, snap_next, cfg)
    assert row2["kind"] == "TICK"
    assert st3.fee_accrued_usd > fee_before


def test_fee_is_added_to_capital(tmp_path):
    cfg = _cfg()
    st = LPState()
    snap0 = {"ts": 1000.0, "price_net_usd": 2.0, "volume_24h": 3_000_000.0,
             "liquidity_usd": 1_000_000.0}
    st, _ = tick(st, snap0, cfg)
    fee_before = st.fee_accrued_usd
    snap1 = {"ts": snap0["ts"] + cfg.interval_s, "price_net_usd": 2.0,
             "volume_24h": 3_000_000.0, "liquidity_usd": 1_000_000.0}
    st, _ = tick(st, snap1, cfg)
    assert st.fee_accrued_usd > fee_before
    assert st.capital_usdc == pytest.approx(st.fee_accrued_usd)  # fee → capital
