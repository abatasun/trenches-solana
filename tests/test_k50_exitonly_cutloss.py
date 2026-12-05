# -*- coding: utf-8 -*-
"""K50 test — cut-loss dini K45 diperluas ke jalur exit-only.

A/B counterfactual (journal 01-09 Sep): 20/101 exit-only = never-woke-up
(MFE<10%, oc<-12%), saving $3.434, nol korban by design.
Aturan: bars>=2 AND mfe<10% AND bar.low <= entry*0.88 → exit -12%, sekali saja.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime.base import ExitOnlyStrategy, OpenPosition


class _Cfg:
    """Stub config dgn param K45 (nilai sama dgn RegimeConfig)."""
    c_cutloss_bars = 2
    c_cutloss_mfe_pct = 10.0
    c_cutloss_exit_pct = 12.0


def _bar(ts, o, h, l, c, v=100):
    return type("B", (), {"ts": ts, "open": o, "high": h, "low": l, "close": c, "volume": v})()


def _strat(entry=1.0, trail_pct=0.15, sl=0.85, max_bars=42):
    s = ExitOnlyStrategy(_Cfg(), "0xabc", "TEST", 1000.0)
    s.pos = OpenPosition(price=entry, ts=1000.0, sl_px=entry * sl, tp_px=None,
                         trail_pct=trail_pct, trail_peak=entry, bars=0, max_bars=max_bars)
    return s


def test_cut_early_triggers_on_deep_bar():
    """Bar 2 dgn low menyentuh -15% & MFE 0% → cut -12% (bukan tunggu trailing)."""
    s = _strat(entry=1.0)
    s.on_bar(_bar(1, 1.0, 1.01, 0.99, 0.995))     # bar 1: sehat (cut butuh bars>=2)
    ev = s.on_bar(_bar(2, 0.995, 1.0, 0.85, 0.87))  # bar 2: low -15%, close -13%
    assert ev is not None and ev.kind == "SELL"
    assert ev.price == 0.88, f"exit di -12% = 0.88, dapat {ev.price}"
    assert "K50 exit-only" in ev.msg
    assert s.pos is None


def test_cut_not_before_min_bars():
    """Bar 1 langsung jatuh -20% → TIDAK cut (bars<2), trailing/SL yang menangani."""
    s = _strat(entry=1.0)
    ev = s.on_bar(_bar(1, 1.0, 1.0, 0.80, 0.82))
    # bar 1: cut butuh bars>=2 → tidak picu. trailing 15%: peak=1.0, trail_px=0.85,
    # close 0.82 < 0.85 → trailing yang exit. Yang penting bukan K50.
    assert ev is not None and ev.kind == "SELL"
    assert "K50" not in ev.msg


def test_woke_up_position_not_cut():
    """Posisi yang pernah MFE>=10% TIDAK pernah di-cut K50 (nol korban)."""
    s = _strat(entry=1.0)
    s.on_bar(_bar(1, 1.0, 1.15, 0.99, 1.10))      # bar 1: high +15% → MFE 15%
    ev = s.on_bar(_bar(2, 1.10, 1.12, 0.80, 0.82))  # bar 2: crash -20% & MFE>=10
    # tidak cut K50; trailing 15%: peak=1.15, trail_px=0.9775, close 0.82 < → trailing exit
    assert ev is not None and ev.kind == "SELL"
    assert "K50" not in ev.msg


def test_no_cut_when_recovery():
    """Bar 2 low menyentuh -12.5% tapi close recover → TIDAK cut (low saja cukup?
    TIDAK — low <= cl_px memang picu. Test sebaliknya: low tidak menyentuh)."""
    s = _strat(entry=1.0)
    s.on_bar(_bar(1, 1.0, 1.01, 0.99, 1.0))
    ev = s.on_bar(_bar(2, 1.0, 1.02, 0.93, 1.01))  # low -7% > -12% → tidak picu
    assert ev is None, "posisi sehat, tidak exit"
    assert s.pos is not None


def test_cut_once_only():
    """Setelah cut, flag _cut_early_done → pos sudah None, tidak re-cut."""
    s = _strat(entry=1.0)
    s.on_bar(_bar(1, 1.0, 1.01, 0.99, 0.995))
    ev = s.on_bar(_bar(2, 0.995, 1.0, 0.85, 0.87))
    assert ev is not None and "K50" in ev.msg
    assert s._cut_early_done is True
    assert s.pos is None  # posisi sudah ditutup — tidak ada on_bar berikutnya


def test_mfe_exactly_10_not_cut():
    """MFE tepat 10% → TIDAK cut (threshold strictly <)."""
    s = _strat(entry=1.0)
    s.on_bar(_bar(1, 1.0, 1.10, 0.99, 1.05))      # MFE = 10.0%
    ev = s.on_bar(_bar(2, 1.05, 1.06, 0.85, 0.86))
    assert ev is not None and ev.kind == "SELL"
    assert "K50" not in ev.msg  # trailing yang exit, bukan K50


def test_tp_still_works_after_k50_code():
    """TP exit-only tetap berfungsi (tidak rusak oleh patch K50)."""
    s = _strat(entry=1.0, trail_pct=None, sl=0.5)
    s.pos.tp_px = 1.4
    s.on_bar(_bar(1, 1.0, 1.01, 0.99, 1.0))
    ev = s.on_bar(_bar(2, 1.0, 1.45, 1.0, 1.42))
    assert ev is not None and ev.kind == "SELL" and ev.price == 1.4
    assert "K50" not in ev.msg
