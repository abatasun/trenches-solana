"""Tests PDF-compliance fix B-1: holders ↑ sebagai syarat Regime B (PDF bab 24 #2)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from regime.state import TokenState
from regime.classifier import classify, REGIME_B
from regime.config import RegimeConfig
import time as T


def _st_momentum_ready(**kw) -> TokenState:
    """Token dgn vol↑ liq↑ close-near-peak — siap jadi B KECUALI holders gagal."""
    now = T.time()
    base = dict(
        token="0xB", symbol="B", pool_address="0xP",
        now_ts=now, pool_created_ts=now - 30 * 86400,
        mcap_usd=10_000_000.0, liquidity_usd=150_000.0,
        bars_4h=[[now - (12 - i) * 14400, 1.0, 1.01, 0.99, 1.0, 1000.0] for i in range(12)],
        liq_history=[100_000.0, 110_000.0, 120_000.0, 130_000.0, 150_000.0],
    )
    base.update(kw)
    st = TokenState(**base)
    for i in range(3):
        st.bars_4h[-3 + i][5] = 2000.0  # vol expanding
    return st


def test_b_with_rising_holders():
    st = _st_momentum_ready(holders_history=[1000, 1050, 1100, 1200, 1350])
    assert classify(st, RegimeConfig()) == REGIME_B


def test_b_blocked_by_falling_holders():
    st = _st_momentum_ready(holders_history=[1500, 1400, 1300, 1200, 1100])
    assert classify(st, RegimeConfig()) != REGIME_B, "holders turun = bukan momentum (PDF)"


def test_b_blocked_by_flat_holders():
    st = _st_momentum_ready(holders_history=[1000, 1000, 1000, 1000, 1000])
    assert classify(st, RegimeConfig()) != REGIME_B, "holders flat ≠ rising (PDF: Holders ↑)"


def test_insufficient_holder_data_not_blocking_fallback():
    """Data holders kurang (2 titik) = belum terbukti arahnya → TIDAK memblok fallback B,
    tapi juga tidak memberi kualifikasi B utama (butuh 5 syarat, holders tak terbukti)."""
    st = _st_momentum_ready(holders_history=[1000, 1100])
    reg = classify(st, RegimeConfig())
    # B utama tidak tercapai (holders tak terbukti) — token jatuh ke fallback/other, bukan error
    assert reg in (REGIME_B, "C_POSTPUMP", "A_EARLY")


def test_holders_rising_semantics():
    st = TokenState(token="0xT", symbol="T", pool_address="0xP")
    st.holders_history = [100, 110, 120, 130, 150]
    assert st.holders_rising(2)
    st.holders_history = [100, 110]
    assert not st.holders_rising(2)  # data kurang
    st.holders_history = []
    assert not st.holders_rising(2)  # kosong
