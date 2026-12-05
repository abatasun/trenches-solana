"""Tests v2.1 fixed — Regime A & C strategies (timing diperbaiki)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from regime.strategies_v2 import EarlyStrategy, PostPumpStrategy
from regime.config import RegimeConfig
from regime.state import Bar4H


def _cfg():
    return RegimeConfig()


def _bar(ts, o, h, l, c, v=1000.0):
    return Bar4H(ts, o, h, l, c, v)


# ═════════ Regime A: Early ═════════
def test_early_pump_detection():
    s = EarlyStrategy(_cfg(), "0xT", "TEST", 1000.0)
    for i in range(22):
        s.on_bar(_bar(1_000_000 + i * 14400, 1.0, 1.01, 0.99, 1.0))
    s.on_bar(_bar(1_100_000, 1.05, 2.2, 1.02, 2.0))
    assert s.pumped and s.peak >= 2.2


def test_early_full_cycle_buy_tp():
    s = EarlyStrategy(_cfg(), "0xT", "TEST", 1000.0)
    for i in range(22):
        s.on_bar(_bar(1_000_000 + i * 14400, 1.0, 1.01, 0.99, 1.0))
    s.on_bar(_bar(1_100_000, 1.05, 2.2, 1.02, 2.0))     # pump
    ts = 1_200_000
    ev = None
    # retrace -25% dari peak
    for i, c in enumerate([1.9, 1.7, 1.5, 1.45, 1.43]):
        ev = s.on_bar(_bar(ts + i * 14400, c, c * 1.02, c * 0.98, c))
    # absorb 8 bar + reclaim: entry saat close >= reclaim level (low×1.10 ≈ 1.5415)
    buy_ev = None
    for i in range(8):
        ev = s.on_bar(_bar(ts + (5 + i) * 14400, 1.43, 1.46, 1.425, 1.44))
        if ev and ev.kind == "BUY":
            buy_ev = ev
            break
    if buy_ev is None:
        ev = s.on_bar(_bar(ts + 13 * 14400, 1.54, 1.58, 1.52, 1.56))  # bar reclaim
        if ev and ev.kind == "BUY":
            buy_ev = ev
    assert buy_ev is not None, "harus entry saat reclaim setelah absorb 8 bar"
    assert s.pos is not None
    entry = buy_ev.price
    # TP1 +40%
    ev2 = s.on_bar(_bar(ts + 20 * 14400, entry * 1.39, entry * 1.41, entry * 1.25, entry * 1.405))
    assert ev2 is not None and ev2.kind == "SELL" and "TP1" in ev2.msg


def test_early_sl_exit():
    s = EarlyStrategy(_cfg(), "0xT", "TEST", 1000.0)
    for i in range(22):
        s.on_bar(_bar(1_000_000 + i * 14400, 1.0, 1.01, 0.99, 1.0))
    s.on_bar(_bar(1_100_000, 1.05, 2.2, 1.02, 2.0))
    ts = 1_200_000
    for i, c in enumerate([1.9, 1.7, 1.5, 1.45, 1.43]):
        s.on_bar(_bar(ts + i * 14400, c, c * 1.02, c * 0.98, c))
    buy_ev = None
    for i in range(8):
        ev = s.on_bar(_bar(ts + (5 + i) * 14400, 1.43, 1.46, 1.425, 1.44))
        if ev and ev.kind == "BUY":
            buy_ev = ev
            break
    if buy_ev is None:
        ev = s.on_bar(_bar(ts + 13 * 14400, 1.54, 1.58, 1.52, 1.56))
        if ev and ev.kind == "BUY":
            buy_ev = ev
    entry = buy_ev.price
    sl_px = entry * 0.65
    ev2 = s.on_bar(_bar(ts + 20 * 14400, sl_px * 1.02, sl_px * 1.03, sl_px * 0.97, sl_px * 0.98))
    assert ev2 is not None and ev2.kind == "SELL" and "SL" in ev2.msg
    assert abs(ev2.outcome_pct + 25.0) < 1.5


# ═════════ Regime C: PostPump ═════════
def _postpump_major_setup():
    s = PostPumpStrategy(_cfg(), "0xP", "PONS", 1000.0, mcap_usd=230_000_000.0)
    px = 0.20
    for i in range(22):
        s.on_bar(_bar(1_000_000 + i * 14400, px, px * 1.01, px * 0.99, px))
        px *= 1.01
    s.on_bar(_bar(1_100_000, px, px * 1.4, px * 0.99, px * 1.38))  # pump +38%
    return s, px * 1.38


def test_postpump_major_entry_at_15pct_retrace():
    s, _ = _postpump_major_setup()
    peak = s.peak
    ts = 1_200_000
    px_r = peak * 0.90  # -10% (belum cukup)
    s.on_bar(_bar(ts, px_r, px_r * 1.02, px_r * 0.98, px_r))
    px_r = peak * 0.84  # -16% ✓ >= 15%
    ev = None
    for i in range(3):
        ev = s.on_bar(_bar(ts + (1 + i) * 14400, px_r, px_r * 1.02, px_r * 0.985, px_r))
    assert ev is not None and ev.kind == "BUY", f"MAJOR entry di retrace >=15%: {ev}"
    assert "MAJOR" in ev.msg


def test_postpump_micro_requires_30pct():
    s = PostPumpStrategy(_cfg(), "0xM", "MICRO", 1000.0, mcap_usd=3_000_000.0)
    px = 1.0
    for i in range(22):
        s.on_bar(_bar(1_000_000 + i * 14400, px, px * 1.01, px * 0.99, px))
        px *= 1.01
    s.on_bar(_bar(1_100_000, px, px * 1.4, px * 0.99, px * 1.38))
    peak = s.peak
    ts = 1_200_000
    px_r = peak * 0.80  # -20% < 30%
    entered = False
    for i in range(5):
        ev = s.on_bar(_bar(ts + i * 14400, px_r, px_r * 1.02, px_r * 0.985, px_r))
        if ev and ev.kind == "BUY":
            entered = True
    assert not entered, "MICRO tidak boleh entry di retrace 20%"


def test_postpump_exit_tp():
    s, _ = _postpump_major_setup()
    peak = s.peak
    ts = 1_200_000
    px_r = peak * 0.84
    ev = None
    for i in range(3):
        ev = s.on_bar(_bar(ts + i * 14400, px_r, px_r * 1.02, px_r * 0.985, px_r))
    entry = ev.price
    tp_px = entry * 1.40
    ev2 = s.on_bar(_bar(ts + 4 * 14400, tp_px * 0.99, tp_px * 1.01, tp_px * 0.98, tp_px))
    assert ev2 is not None and ev2.kind == "SELL" and "+40%" in ev2.msg
