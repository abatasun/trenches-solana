# -*- coding: utf-8 -*-
"""K30b test — live-exit check: live-TP & live-trailing (dengan live-SL K13).

Desain (keputusan user): trigger SAMA dgn bar-based, hanya WAKTU eksekusi yang
dipercepat. Anti-spike: TP/trail exit wajib konfirmasi 2 pembacaan berurutan
(spike pool tipis sesaat tidak mengeksekusi — kasus PIXELCAT +836% sesaat).
SL live tetap tanpa konfirmasi (proteksi rugi jangan ditunda).
ctx exit_mode="live" → evaluasi bisa memisahkan live vs bar-exit.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.strategies_v2 import PostPumpStrategy
from regime.config import RegimeConfig
from regime.base import OpenPosition


def _strat_with_pos(entry=1.0, sl=0.65, tp=1.4, trail=0.2, peak=None):
    s = PostPumpStrategy(RegimeConfig(), "0xT", "T", 1000.0, mcap_usd=200_000_000.0)
    s.pos = OpenPosition(price=entry, ts=1000, sl_px=entry * sl,
                         tp_px=(entry * tp if tp else None),
                         trail_pct=trail, trail_peak=peak if peak else entry,
                         bars=2, max_bars=42)
    return s


def _st():
    class _S:  # stub state
        pass
    return _S()


def test_live_tp_first_read_is_confirm_only():
    """Bacaan pertama >= TP → TIDAK exit (tunggu konfirmasi cycle berikut)."""
    s = _strat_with_pos(entry=1.0, tp=1.4)
    out = engine._live_sl_exit(_st(), s, live_px=1.5)
    assert out is None, out


def test_live_tp_second_read_exits():
    """Dua cycle berurutan >= TP → exit live dgn exit_mode=live."""
    s = _strat_with_pos(entry=1.0, tp=1.4)
    st = _st()
    assert engine._live_sl_exit(st, s, live_px=1.5) is None
    out = engine._live_sl_exit(st, s, live_px=1.45)
    assert out is not None and out.kind == "SELL", out
    assert "K30b" in out.msg and "konfirmasi" in out.msg
    assert out.ctx.get("exit_mode") == "live"
    assert abs(out.outcome_pct - 45.0) < 1e-9  # exit 1.45 vs entry 1.0


def test_live_tp_spike_does_not_execute():
    """Spike 1 cycle lalu turun → konfirmasi di-reset, tidak exit (anti-spike)."""
    s = _strat_with_pos(entry=1.0, tp=1.4)
    st = _st()
    assert engine._live_sl_exit(st, s, live_px=1.6) is None  # spike, konfirmasi=1
    assert engine._live_sl_exit(st, s, live_px=1.1) is None  # turun → reset
    assert getattr(st, "_live_tp_confirm", 0) == 0


def test_live_trail_second_read_exits():
    """Trailing live (posisi trail-only tanpa TP — posisi D lama): 2 cycle → exit."""
    s = _strat_with_pos(entry=1.0, tp=None, trail=0.2, peak=1.0)
    st = _st()
    # naik ke 1.5 (peak live naik, trigger 1.2) → belum di bawah trigger
    assert engine._live_sl_exit(st, s, live_px=1.5) is None
    # turun ke 1.1 < 1.2 → konfirmasi pertama
    assert engine._live_sl_exit(st, s, live_px=1.1) is None
    # cycle berikut masih 1.05 → exit
    out = engine._live_sl_exit(st, s, live_px=1.05)
    assert out is not None and out.kind == "SELL", out
    assert "trailing" in out.msg and "K30b" in out.msg
    assert out.ctx.get("exit_mode") == "live"


def test_live_sl_still_instant():
    """SL live tetap instan tanpa konfirmasi (proteksi rugi, K13)."""
    s = _strat_with_pos(entry=1.0, sl=0.65)
    out = engine._live_sl_exit(_st(), s, live_px=0.60)
    assert out is not None and out.kind == "SELL", out
    assert "SL live-check" in out.msg


def test_price_recovered_resets_confirm():
    """Harga kembali aman → konfirmasi trailing reset (posisi tanpa TP)."""
    s = _strat_with_pos(entry=1.0, tp=None, trail=0.2, peak=1.0)
    st = _st()
    assert engine._live_sl_exit(st, s, live_px=1.5) is None
    assert engine._live_sl_exit(st, s, live_px=1.1) is None  # konfirmasi=1
    assert engine._live_sl_exit(st, s, live_px=1.4) is None  # pulih → reset
    assert getattr(st, "_live_trail_confirm", 0) == 0
