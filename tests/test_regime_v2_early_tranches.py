"""Tests A-1: Entry 3-tranche Regime A (PDF bab 8: E1 reclaim/E2 retest/E3 momentum)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from regime.strategies_v2 import EarlyStrategy
from regime.config import RegimeConfig
from regime.state import Bar4H
import time as T


def _cfg():
    return RegimeConfig()


def _bar(ts, o, h, l, c, v=1000.0):
    return Bar4H(ts, o, h, l, c, v)


def _pump_and_absorb(s: EarlyStrategy, ts0=1_000_000.0):
    """Bawa machine ke kondisi pumped + absorbed (siap entry)."""
    for i in range(22):
        s.on_bar(_bar(ts0 + i * 14400, 1.0, 1.01, 0.99, 1.0))
    s.on_bar(_bar(ts0 + 22 * 14400, 1.05, 2.2, 1.02, 2.0))  # pump
    ts = ts0 + 1_200_000
    for i, c in enumerate([1.9, 1.7, 1.5, 1.45, 1.43]):
        s.on_bar(_bar(ts + i * 14400, c, c * 1.02, c * 0.98, c))
    # 8 absorb bar (no new low) — syarat early_absorb_bars=8
    for i in range(8):
        s.on_bar(_bar(ts + (5 + i) * 14400, 1.43, 1.46, 1.425, 1.44))
    return ts + 13 * 14400


def test_e1_full_capital_split_into_3():
    """E1 = 40% capital, sisa 60% menunggu E2/E3 (PDF bab 8)."""
    s = EarlyStrategy(_cfg(), "0xA", "TEST", 1000.0)
    ts = _pump_and_absorb(s)
    ev = s.on_bar(_bar(ts, 1.50, 1.58, 1.49, 1.56))  # reclaim (close > low×1.10)
    assert ev is not None and ev.kind == "BUY"
    assert abs(ev.usd - 400.0) < 1, f"E1 harus 40% capital, dapat {ev.usd}"


def test_e2_retest_adds_30pct():
    """E2 = retest level reclaim tanpa breakdown → +30% capital."""
    s = EarlyStrategy(_cfg(), "0xA", "TEST", 1000.0)
    ts = _pump_and_absorb(s)
    ev1 = s.on_bar(_bar(ts, 1.50, 1.58, 1.49, 1.56))
    assert ev1 and ev1.kind == "BUY"
    # retest: turun ke area reclaim level (~1.54) tanpa breakdown SL (0.65×avg)
    ev2 = s.on_bar(_bar(ts + 14400, 1.55, 1.56, 1.53, 1.54))
    assert ev2 is not None and ev2.kind == "BUY", f"E2 retest harus BUY: {ev2}"
    assert abs(ev2.usd - 300.0) < 1, f"E2 harus 30% capital, dapat {ev2.usd}"


def test_e3_momentum_adds_30pct():
    """E3 = momentum expansion (new high post-entry) → sisa 30% capital."""
    s = EarlyStrategy(_cfg(), "0xA", "TEST", 1000.0)
    ts = _pump_and_absorb(s)
    s.on_bar(_bar(ts, 1.50, 1.58, 1.49, 1.56))          # E1
    s.on_bar(_bar(ts + 14400, 1.55, 1.56, 1.53, 1.54))  # E2
    # momentum: close > max tranche price ×1.03 (1.56×1.03=1.607)
    ev3 = s.on_bar(_bar(ts + 2 * 14400, 1.60, 1.66, 1.58, 1.64))
    assert ev3 is not None and ev3.kind == "BUY", f"E3 momentum harus BUY: {ev3}"
    assert abs(ev3.usd - 300.0) < 1, f"E3 harus 30% capital, dapat {ev3.usd}"


def test_no_e4_after_full_tranches():
    """Setelah 3 tranche habis, tidak ada entry lagi (bukan all-in loop)."""
    s = EarlyStrategy(_cfg(), "0xA", "TEST", 1000.0)
    ts = _pump_and_absorb(s)
    s.on_bar(_bar(ts, 1.50, 1.58, 1.49, 1.56))
    s.on_bar(_bar(ts + 14400, 1.55, 1.56, 1.53, 1.54))
    s.on_bar(_bar(ts + 2 * 14400, 1.60, 1.66, 1.58, 1.64))
    ev4 = s.on_bar(_bar(ts + 3 * 14400, 1.65, 1.70, 1.62, 1.68))
    assert ev4 is None or ev4.kind != "BUY", "tidak boleh tranche ke-4"


def test_sl_covers_combined_position():
    """SL -25% dari avg entry gabungan 3 tranche."""
    s = EarlyStrategy(_cfg(), "0xA", "TEST", 1000.0)
    ts = _pump_and_absorb(s)
    s.on_bar(_bar(ts, 1.50, 1.58, 1.49, 1.56))
    s.on_bar(_bar(ts + 14400, 1.55, 1.56, 1.53, 1.54))
    s.on_bar(_bar(ts + 2 * 14400, 1.60, 1.66, 1.58, 1.64))
    # avg harus sekitar 1.56
    assert s.pos is not None
    assert 1.50 < s.pos.price < 1.60, f"avg entry gabungan: {s.pos.price}"
    sl_expected = s.pos.price * 0.75  # K68: SL -25%
    assert abs(s.pos.sl_px - sl_expected) < 0.01
