"""Tests Major Dip Reclaim — machine pure logic (deterministik)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from major_dip.machine import MajorDipMachine, Bar
from major_dip.config import MDConfig


def _cfg():
    return MDConfig()


def _m():
    return MajorDipMachine("0xTEST", "TEST", _cfg())


def _bar(ts, o, h, l, c, v=1000.0):
    return Bar(ts, o, h, l, c, v)


def _feed_flat(m, n=22, px=1.0, ts0=1000000.0):
    """n bar flat (untuk baseline)."""
    for i in range(n):
        m.on_bar(_bar(ts0 + i * 14400, px, px * 1.01, px * 0.99, px))


def test_pump_detection():
    m = _m()
    _feed_flat(m, 22, 1.0)
    # pump bar: close 1.40 (+40% > 30%)
    ev = m.on_bar(_bar(2000000.0, 1.05, 1.45, 1.02, 1.40))
    assert m.state == "PUMPED"
    assert ev is None  # pump bukan event buy


def test_retrace_then_absorb_then_buy():
    m = _m()
    _feed_flat(m, 22, 1.0)
    m.on_bar(_bar(2000000.0, 1.05, 1.45, 1.02, 1.40))  # pump
    ts = 2000000.0 + 14400
    # retrace: 3 bar turun ke -16% dari peak 1.45 → target close <= 1.217
    ev = None
    for i, c in enumerate([1.30, 1.25, 1.20]):
        ev = m.on_bar(_bar(ts + i * 14400, c * 1.01, c * 1.02, c * 0.99, c))
    assert m.state == "RETRACING"
    # absorb: 3 bar no-new-low (low di atas low_since)
    for i in range(3):
        ev = m.on_bar(_bar(ts + (3 + i) * 14400, 1.20, 1.23, 1.195, 1.21))
    assert ev is not None and ev["kind"] == "BUY"
    assert ev["price"] > 0
    assert m.state == "IN_POSITION"


def test_sl_exit():
    m = _m()
    _feed_flat(m, 22, 1.0)
    m.on_bar(_bar(2000000.0, 1.05, 1.45, 1.02, 1.40))
    ts = 2000000.0 + 14400
    for i, c in enumerate([1.30, 1.25, 1.20]):
        m.on_bar(_bar(ts + i * 14400, c * 1.01, c * 1.02, c * 0.99, c))
    ev = None
    for i in range(3):
        ev = m.on_bar(_bar(ts + (3 + i) * 14400, 1.20, 1.23, 1.195, 1.21))
    entry_px = ev["price"]
    # bar SL: low menembus -15%
    sl_px = entry_px * 0.85
    ev2 = m.on_bar(_bar(ts + 7 * 14400, sl_px * 1.02, sl_px * 1.03, sl_px * 0.98, sl_px * 0.99))
    assert ev2 is not None and ev2["kind"] == "SELL"
    assert abs(ev2["outcome_pct"] + 15.0) < 1.0
    assert m.state == "WATCHING"  # kembali scan


def test_tp_exit():
    m = _m()
    _feed_flat(m, 22, 1.0)
    m.on_bar(_bar(2000000.0, 1.05, 1.45, 1.02, 1.40))
    ts = 2000000.0 + 14400
    for i, c in enumerate([1.30, 1.25, 1.20]):
        m.on_bar(_bar(ts + i * 14400, c * 1.01, c * 1.02, c * 0.99, c))
    ev = None
    for i in range(3):
        ev = m.on_bar(_bar(ts + (3 + i) * 14400, 1.20, 1.23, 1.195, 1.21))
    entry_px = ev["price"]
    tp_px = entry_px * 1.15
    ev2 = m.on_bar(_bar(ts + 7 * 14400, tp_px * 0.99, tp_px * 1.02, tp_px * 0.98, tp_px))
    assert ev2 is not None and ev2["kind"] == "SELL"
    assert abs(ev2["outcome_pct"] - 15.0) < 1.0


def test_sl_checked_before_tp_same_bar():
    """Konservatif: bar yang menyentuh TP dan SL sekaligus → SL yang dihitung."""
    m = _m()
    _feed_flat(m, 22, 1.0)
    m.on_bar(_bar(2000000.0, 1.05, 1.45, 1.02, 1.40))
    ts = 2000000.0 + 14400
    for i, c in enumerate([1.30, 1.25, 1.20]):
        m.on_bar(_bar(ts + i * 14400, c * 1.01, c * 1.02, c * 0.99, c))
    ev = None
    for i in range(3):
        ev = m.on_bar(_bar(ts + (3 + i) * 14400, 1.20, 1.23, 1.195, 1.21))
    entry_px = ev["price"]
    # bar jangkungan: high >= TP, low <= SL
    ev2 = m.on_bar(_bar(ts + 7 * 14400, entry_px, entry_px * 1.20,
                        entry_px * 0.80, entry_px))
    assert ev2["outcome_pct"] < 0  # SL yang terpilih


def test_timeout_exit():
    m = _m()
    _feed_flat(m, 22, 1.0)
    m.on_bar(_bar(2000000.0, 1.05, 1.45, 1.02, 1.40))
    ts = 2000000.0 + 14400
    for i, c in enumerate([1.30, 1.25, 1.20]):
        m.on_bar(_bar(ts + i * 14400, c * 1.01, c * 1.02, c * 0.99, c))
    for i in range(3):
        m.on_bar(_bar(ts + (3 + i) * 14400, 1.20, 1.23, 1.195, 1.21))
    # 43 bar sideways tanpa TP/SL
    ev = None
    for i in range(43):
        ev = m.on_bar(_bar(ts + (6 + i) * 14400, 1.21, 1.22, 1.20, 1.21))
        if ev:
            break
    assert ev is not None and ev["kind"] == "SELL"
    assert "timeout" in ev["msg"]


def test_rebound_resets_to_pumped():
    """Retracing lalu rebound >98% peak → kembali PUMPED (bukan entry di rebound)."""
    m = _m()
    _feed_flat(m, 22, 1.0)
    m.on_bar(_bar(2000000.0, 1.05, 1.45, 1.02, 1.40))
    ts = 2000000.0 + 14400
    for i, c in enumerate([1.30, 1.25, 1.20]):
        m.on_bar(_bar(ts + i * 14400, c * 1.01, c * 1.02, c * 0.99, c))
    assert m.state == "RETRACING"
    # rebound bar: close balik ke dekat peak
    m.on_bar(_bar(ts + 3 * 14400, 1.40, 1.44, 1.38, 1.43))
    assert m.state == "PUMPED"
