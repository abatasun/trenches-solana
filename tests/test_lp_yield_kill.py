# -*- coding: utf-8 -*-
"""Test kill-switch LP Yield (MDD & usia+PnL)."""
from lp_yield.runner import check_kill
from lp_yield.state import LPState
from lp_yield.config import LPConfig


def _state(peak, fee, il, started_days_ago=0):
    st = LPState()
    st.peak_equity_usd = peak
    st.fee_accrued_usd = fee
    st.il_accrued_usd = il
    st.started_ts = __import__("time").time() - started_days_ago * 86400
    return st


def test_mdd_breach_kills():
    st = _state(peak=6500, fee=100, il=0)
    cfg = LPConfig()
    reason = check_kill(st, cfg, equity_now=5100)  # MDD 21.5%
    assert reason is not None and "MDD" in reason


def test_mdd_ok_continues():
    st = _state(peak=6500, fee=100, il=0)
    cfg = LPConfig()
    assert check_kill(st, cfg, equity_now=5500) is None  # MDD 15.4%


def test_age_and_negative_pnl_kills():
    st = _state(peak=6500, fee=-50, il=0, started_days_ago=35)
    cfg = LPConfig()
    reason = check_kill(st, cfg, equity_now=6000)
    assert reason is not None and "PnL" in reason


def test_age_but_profitable_continues():
    st = _state(peak=6500, fee=150, il=0, started_days_ago=35)
    cfg = LPConfig()
    assert check_kill(st, cfg, equity_now=6000) is None


def test_young_bot_no_kill_even_negative():
    st = _state(peak=6500, fee=-50, il=0, started_days_ago=5)
    cfg = LPConfig()
    assert check_kill(st, cfg, equity_now=6000) is None
