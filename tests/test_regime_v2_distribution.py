"""Tests C-1: distribution gate Regime C (PDF bab 13 Type-2)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from regime.strategies_v2 import PostPumpStrategy
from regime.config import RegimeConfig
from regime.state import Bar4H


def _cfg():
    return RegimeConfig()


def _bar(ts, o, h, l, c, v=1000.0):
    return Bar4H(ts, o, h, l, c, v)


def _pumped_major(ts0=1_000_000.0):
    s = PostPumpStrategy(_cfg(), "0xP", "PONS", 1000.0, mcap_usd=230_000_000.0)
    px = 0.20
    for i in range(22):
        s.on_bar(_bar(ts0 + i * 14400, px, px * 1.01, px * 0.99, px))
        px *= 1.01
    s.on_bar(_bar(ts0 + 22 * 14400, px, px * 1.4, px * 0.99, px * 1.38))  # pump
    return s, ts0 + 1_200_000


def test_healthy_dip_still_enters():
    """Dip sehat (1 rally, no repeated lower-highs) → entry tetap jalan."""
    s, ts = _pumped_major()
    peak = s.peak
    # retrace 16% langsung (satu leg turun), absorb 3 bar
    px_r = peak * 0.84
    ev = None
    for i in range(3):
        ev = s.on_bar(_bar(ts + i * 14400, px_r, px_r * 1.01, px_r * 0.985, px_r))
    assert ev is not None and ev.kind == "BUY", f"dip sehat harus entry: {ev}"
    assert not s.distribution_blocked


def test_distribution_blocks_entry():
    """4 lower-highs + rejection (Type-2) → entry diblokir walau retrace & absorb terpenuhi."""
    s, ts = _pumped_major()
    peak = s.peak
    i = 0
    # 4 rally-reject: high makin rendah, close rejection jelas (< 0.97×high)
    for rally in range(4):
        base_f = 0.90 - rally * 0.02
        px_r = peak * base_f
        s.on_bar(_bar(ts + i * 14400, px_r * 0.97, px_r, px_r * 0.985, px_r * 0.93)); i += 1
        px_r2 = peak * (0.84 - rally * 0.005)
        s.on_bar(_bar(ts + i * 14400, px_r2, px_r2 * 1.005, px_r2 * 0.98, px_r2)); i += 1
    # absorb bars (no new low) — syarat terpenuhi
    for j in range(3):
        s.on_bar(_bar(ts + i * 14400 + j * 14400, px_r2, px_r2 * 1.01, px_r2 * 0.99, px_r2))
    assert s.distribution_blocked, "repeated rejection harus memicu distribution_blocked"
    # dan tidak ada entry di absorb bars (semua None/NOTE)
    # verifikasi via satu bar lagi: hasil bukan BUY
    ev = s.on_bar(_bar(ts + i * 14400 + 3 * 14400, px_r2, px_r2 * 1.02, px_r2 * 0.99, px_r2 * 1.01))
    assert ev is None or ev.kind != "BUY", f"distribusi harus diblokir: {ev}"


def test_rally_high_resets_counter_on_new_high():
    """New high di atas rally sebelumnya → counter reset (bukan distribusi)."""
    s, ts = _pumped_major()
    peak = s.peak
    # rally 1: high 0.95 peak + rejection (close 0.92×high) → count 1
    s.on_bar(_bar(ts, peak * 0.94, peak * 0.95, peak * 0.92, peak * 0.95 * 0.93))
    assert s.lower_high_count == 1, f"rejection harus count: {s.lower_high_count}"
    # rally 2: high BARU melewati pump peak (uptrend lanjut) → counter reset
    s.on_bar(_bar(ts + 14400, peak * 0.99, peak * 1.01, peak * 0.98, peak * 1.005))
    assert s.lower_high_count == 0, "new high harus reset counter"
