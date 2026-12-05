"""Tests Regime v2.0 — TokenState derived helpers + classifier (deterministik)."""
import sys, time as T
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from regime.state import TokenState
from regime.classifier import classify, REGIME_A, REGIME_B, REGIME_C, REGIME_D, REGIME_DEAD
from regime.config import RegimeConfig


def _cfg():
    return RegimeConfig()


def _st(**kw) -> TokenState:
    now = T.time()
    base = dict(
        token="0xTEST", symbol="TEST", pool_address="0xPOOL",
        now_ts=now, pool_created_ts=now - 12 * 3600,
        mcap_usd=3_000_000.0, liquidity_usd=100_000.0,
        migrated=False,
        bars_4h=[[now - (12 - i) * 14400, 1.0, 1.01, 0.99, 1.0, 1000.0] for i in range(12)],
    )
    base.update(kw)
    return TokenState(**base)


# ---------- derived helpers ----------
def test_age():
    st = _st()
    assert abs(st.age_s() - 12 * 3600) < 1


def test_retrace_from_peak():
    st = _st()
    st.bars_4h[-1][4] = 0.7  # close turun ke 70% dari high 1.01
    r = st.retrace_from_peak_pct()
    assert r is not None and r < -25


def test_vol_expanding():
    st = _st()
    # 3 bar terakhir vol 3000 vs prior 1000 → expanding
    for i in range(3):
        st.bars_4h[-3 + i][5] = 3000.0
    assert st.vol_expanding()


def test_vol_collapsed():
    st = _st()
    for i in range(3):
        st.bars_4h[-3 + i][5] = 50.0  # vs prior 1000
    assert st.vol_collapsed()


# ---------- classifier ----------
def test_early_young_microcap():
    assert classify(_st(), _cfg()) == REGIME_A


def test_older_than_72h_not_early():
    st = _st(pool_created_ts=T.time() - 200 * 3600)
    assert classify(st, _cfg()) != REGIME_A


def test_migrated_beats_all():
    st = _st(migrated=True)
    assert classify(st, _cfg()) == REGIME_D


def test_dead_beats_all():
    st = _st()
    for i in range(3):
        st.bars_4h[-3 + i][5] = 10.0
    assert classify(st, _cfg()) == REGIME_DEAD


def test_postpump_micro_30pct():
    st = _st()
    st.bars_4h[-1][4] = 0.65  # -35% dari peak 1.01
    assert classify(st, _cfg()) == REGIME_C


def test_postpump_major_15pct():
    st = _st(mcap_usd=230_000_000.0)
    st.bars_4h[-1][4] = 0.83  # -18% dari peak
    assert classify(st, _cfg()) == REGIME_C


def test_momentum_demand_alive():
    st = _st()
    for i in range(3):
        st.bars_4h[-3 + i][5] = 2000.0  # vol expanding
    st.liquidity_usd = 150_000.0
    st.liq_history = [100_000.0, 110_000.0, 120_000.0, 130_000.0, 150_000.0]
    st.holders_history = [1000, 1050, 1100, 1200, 1350]  # holders ↑ (PDF bab 24 #2)
    assert classify(st, _cfg()) == REGIME_B
    # tanpa holders ↑ → BUKAN B (PDF syarat 5 poin, bukan 4)
    st2 = _st()
    for i in range(3):
        st2.bars_4h[-3 + i][5] = 2000.0
    st2.liquidity_usd = 150_000.0
    st2.liq_history = [100_000.0, 110_000.0, 120_000.0, 130_000.0, 150_000.0]
    st2.holders_history = [1500, 1400, 1300, 1200, 1100]  # holders turun
    assert classify(st2, _cfg()) != REGIME_B, "holders turun = bukan momentum (PDF)"


def test_transition_early_to_postpump():
    """Token muda naik lalu dump -35% → regime berganti A → C."""
    st = _st()
    assert classify(st, _cfg()) == REGIME_A
    st.bars_4h[-1][4] = 0.6  # dump
    assert classify(st, _cfg()) == REGIME_C
