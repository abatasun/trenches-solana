"""Regression test: pool-age gate (bukan umur data CSV) — fix 31/08."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from trenches.machine import PostPumpReclaimMachine, MarketSnapshot
from trenches.config import TrenchesConfig


def _cfg():
    return TrenchesConfig.from_settings(capital_usd=1000, min_liquidity_usd=0,
                                        max_token_age_s=86400)


def test_old_pool_rejected():
    """Pool umur 90 hari (bukan trench) → tetap INIT, tidak qualify."""
    m = PostPumpReclaimMachine("OLDPOOL", _cfg())
    snap = MarketSnapshot(ts=1000000.0, price_usd=1.0, volume_usd=5000.0,
                          liquidity_usd=100000.0, pool_created_ts=1000000.0 - 90 * 86400)
    m.step(snap)
    assert m.state.name == "INIT"


def test_young_pool_qualifies():
    """Pool umur 2 hari → WATCHING (lolos gate)."""
    m = PostPumpReclaimMachine("NEWPOOL", _cfg())
    snap = MarketSnapshot(ts=1000000.0, price_usd=1.0, volume_usd=5000.0,
                          liquidity_usd=100000.0, pool_created_ts=1000000.0 - 2 * 86400)
    m.step(snap)
    assert m.state.name == "WATCHING"


def test_missing_created_ts_backward_compat():
    """Snapshot tanpa pool_created_ts (data lama) → perilaku lama (qualify)."""
    m = PostPumpReclaimMachine("NOCREATED", _cfg())
    snap = MarketSnapshot(ts=1000000.0, price_usd=1.0, volume_usd=5000.0,
                          liquidity_usd=100000.0, pool_created_ts=None)
    m.step(snap)
    assert m.state.name == "WATCHING"
