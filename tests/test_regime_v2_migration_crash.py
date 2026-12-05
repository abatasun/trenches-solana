"""Regression test D-loss 0xb1366b: crash bar tidak boleh jadi basis migrasi."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from regime.config import RegimeConfig
from regime.strategies_bd import MigratedStrategy
from regime.state import Bar4H


def _bar(ts, o, h, l, c, v):
    return Bar4H(ts, o, h, l, c, v)


def test_crash_bar_not_used_as_migration_basis():
    cfg = RegimeConfig()
    s = MigratedStrategy(cfg, "0xTEST", "TEST", 1000.0)
    # bar crash: range 80% (h=1.0, l=0.2)
    ev = s.on_bar(_bar(1_000, 0.9, 1.0, 0.2, 0.25, 500_000))
    assert ev is None
    assert s.migration_price == 0.0  # TIDAK di-anchor ke crash bar


def test_demand_reset_when_crash_in_between():
    cfg = RegimeConfig()
    s = MigratedStrategy(cfg, "0xTEST", "TEST", 1000.0)
    # anchor di bar stabil
    s.on_bar(_bar(1_000, 1.0, 1.02, 0.99, 1.0, 100_000))
    assert s.migration_price > 0
    # 2 bar demand ok
    s.on_bar(_bar(2_000, 1.0, 1.03, 0.98, 1.01, 100_000))
    s.on_bar(_bar(3_000, 1.01, 1.04, 0.99, 1.02, 100_000))
    db = s.demand_bars
    assert db == 2
    # crash bar di antara → demand reset
    s.on_bar(_bar(4_000, 1.02, 1.05, 0.2, 0.25, 500_000))
    assert s.demand_bars == 0


def test_normal_migration_entry_still_works():
    cfg = RegimeConfig()
    s = MigratedStrategy(cfg, "0xTEST", "TEST", 1000.0)
    s.on_bar(_bar(1_000, 1.0, 1.02, 0.99, 1.0, 100_000))
    for i in range(2, 5):
        s.on_bar(_bar(i * 1_000, 1.0, 1.03, 0.98, 1.01, 100_000))
    assert s.pos is not None  # 3 bar demand = entry
