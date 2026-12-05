"""Tests v2.2 — Regime B (Momentum) & D (Migrated) strategies."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from regime.strategies_bd import MomentumStrategy, MigratedStrategy
from regime.config import RegimeConfig
from regime.state import Bar4H


def _cfg():
    return RegimeConfig()


def _bar(ts, o, h, l, c, v=1000.0):
    return Bar4H(ts, o, h, l, c, v)


# ═════════ Regime B: Momentum ═════════
def test_momentum_entry_near_peak():
    s = MomentumStrategy(_cfg(), "0xB", "MOM", 1000.0)
    s.peak = 2.0  # set oleh engine dari bars
    ev = s.on_bar(_bar(2_000_000, 1.9, 1.95, 1.88, 1.92))  # close 96% dari peak
    assert ev is not None and ev.kind == "BUY"
    assert ev.price > 0


def test_momentum_no_entry_far_from_peak():
    s = MomentumStrategy(_cfg(), "0xB", "MOM", 1000.0)
    s.peak = 2.0
    ev = s.on_bar(_bar(2_000_000, 1.5, 1.55, 1.45, 1.5))  # close 75% dari peak
    assert ev is None or ev.kind != "BUY"


def test_momentum_trailing_exit_after_runup():
    s = MomentumStrategy(_cfg(), "0xB", "MOM", 1000.0)
    s.peak = 2.0
    ev = s.on_bar(_bar(2_000_000, 1.9, 1.95, 1.88, 1.92))
    entry = ev.price
    # runup ke 2.6 — K30: TP +30% (1.92×1.30=2.496) → high 2.6 kena TP
    ev2 = s.on_bar(_bar(2_100_000, 2.3, 2.6, 2.25, 2.5))
    assert ev2 is not None and ev2.kind == "SELL"
    assert "TP +30" in ev2.msg
    assert ev2.outcome_pct >= 29.0


def test_momentum_hard_sl():
    s = MomentumStrategy(_cfg(), "0xB", "MOM", 1000.0)
    s.peak = 2.0
    ev = s.on_bar(_bar(2_000_000, 1.9, 1.95, 1.88, 1.92))
    entry = ev.price
    sl_px = entry * 0.85  # -15%
    ev2 = s.on_bar(_bar(2_100_000, sl_px * 1.02, sl_px * 1.03, sl_px * 0.97, sl_px * 0.98))
    assert ev2 is not None and ev2.kind == "SELL" and "SL" in ev2.msg
    assert abs(ev2.outcome_pct + 15.0) < 1.0


def test_momentum_timeout():
    s = MomentumStrategy(_cfg(), "0xB", "MOM", 1000.0)
    s.peak = 2.0
    ev = s.on_bar(_bar(2_000_000, 1.9, 1.95, 1.88, 1.92))
    entry = ev.price
    ev2 = None
    for i in range(cfg_hold := 85):  # > max 84 bar
        ev2 = s.on_bar(_bar(2_100_000 + i * 14400, entry * 1.01, entry * 1.02,
                            entry * 0.995, entry * 1.005))
        if ev2 and ev2.kind == "SELL":
            break
    assert ev2 is not None and ev2.kind == "SELL" and "timeout" in ev2.msg


# ═════════ Regime D: Migrated ═════════
def test_migrated_demand_hold_entry():
    s = MigratedStrategy(_cfg(), "0xD", "MIG", 1000.0)
    # migration: 4 bar close di atas migration price *0.95
    px = 1.0
    ev = None
    for i in range(4):
        px *= 1.01
        ev = s.on_bar(_bar(3_000_000 + i * 14400, px, px * 1.02, px * 0.99, px))
    assert ev is not None and ev.kind == "BUY"
    assert "migrated" in ev.msg.lower() or "demand" in ev.msg.lower()


def test_migrated_resets_on_dump():
    s = MigratedStrategy(_cfg(), "0xD", "MIG", 1000.0)
    px = 1.0
    s.on_bar(_bar(3_000_000, px, px * 1.02, px * 0.99, px))
    s.on_bar(_bar(3_100_000, px, px * 1.02, px * 0.99, px))
    # dump -10% → reset counter
    s.on_bar(_bar(3_200_000, px * 0.9, px * 0.92, px * 0.88, px * 0.9))
    # naik lagi 2 bar (counter baru 2 < 3) → belum entry
    ev = None
    for i in range(2):
        ev = s.on_bar(_bar(3_300_000 + i * 14400, px * 0.91, px * 0.93, px * 0.90, px * 0.92))
    assert ev is None or ev.kind != "BUY"
    # bar ke-3 → entry
    ev = s.on_bar(_bar(3_400_000, px * 0.92, px * 0.94, px * 0.91, px * 0.93))
    assert ev is not None and ev.kind == "BUY"


def test_migrated_trailing_exit():
    s = MigratedStrategy(_cfg(), "0xD", "MIG", 1000.0)
    px = 1.0
    ev = None
    for i in range(4):
        px *= 1.01
        ev = s.on_bar(_bar(3_000_000 + i * 14400, px, px * 1.02, px * 0.99, px))
    entry = ev.price
    # runup ke 1.6 — K30: TP +40% (entry~1.04×1.40=1.456) → high 1.6 kena TP
    ev2 = s.on_bar(_bar(3_100_000, 1.4, 1.6, 1.35, 1.55))
    assert ev2 is not None and ev2.kind == "SELL" and "TP +40" in ev2.msg


def test_migrated_sl():
    s = MigratedStrategy(_cfg(), "0xD", "MIG", 1000.0)
    px = 1.0
    ev = None
    for i in range(4):
        px *= 1.01
        ev = s.on_bar(_bar(3_000_000 + i * 14400, px, px * 1.02, px * 0.99, px))
    entry = ev.price
    sl_px = entry * 0.80  # -20%
    ev2 = s.on_bar(_bar(3_100_000, sl_px * 1.02, sl_px * 1.03, sl_px * 0.97, sl_px * 0.98))
    assert ev2 is not None and ev2.kind == "SELL" and "SL" in ev2.msg
