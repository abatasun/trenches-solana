# -*- coding: utf-8 -*-
"""[P2 09/10] D_MIGRATED trailing 20% -> 15% ; [K-P3 13/10] 15% -> 10%.

Bukti A/B (tools/trail_ab_replay.py, path bar SAMA, OOS split 01/10):
  15% vs 10% -> ALL Δ+$8.530 p=0,000 (Sep +$6.177 / Okt +$2.353)
  tetap menang walau fill=close: Δ+$3.846 p=0,003
Laporan: logs/archive/oos_ab_test_wr_pf_20261013.md
"""
from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from regime.config import RegimeConfig          # noqa: E402
from regime.state import Bar4H                   # noqa: E402
from regime.strategies_bd import MigratedStrategy  # noqa: E402

T0 = 1_800_000_000.0
H = 14400.0


def bar(i, o, h, l, c):
    return Bar4H(ts=T0 + i * H, open=o, high=h, low=l, close=c, volume=100.0)


def _prelude():
    """anchor migrasi -> demand 3 bar -> BUY @1.00 (demand_hold=3) -> bar peak 1.35."""
    return [
        bar(0, 1.00, 1.02, 0.99, 1.00),
        bar(1, 1.00, 1.02, 0.99, 1.00),
        bar(2, 1.00, 1.02, 0.99, 1.00),
        bar(3, 1.00, 1.02, 0.99, 1.00),   # BUY @1.00
        bar(4, 1.00, 1.35, 0.99, 1.34),   # peak 1.35 (TP +40% = 1.40 belum kena)
    ]


def path_retrace_17pct():
    """peak 1.35 -> low 1.10 (retrace 18,5% dari peak)."""
    return _prelude() + [bar(5, 1.34, 1.34, 1.10, 1.12)]


def path_low_1_18():
    """peak 1.35 -> low 1.18: 10% (lvl 1.215) KENA, 15% (lvl 1.1475) TIDAK."""
    return _prelude() + [bar(5, 1.20, 1.21, 1.18, 1.19)]


def run(cfg, path):
    s = MigratedStrategy(cfg, "0x" + "ab" * 8, "AAA", 1000.0)
    evs = [e for e in (s.on_bar(b) for b in path) if e]
    return evs, [e for e in evs if e.kind == "BUY"], [e for e in evs if e.kind == "SELL"]


def test_config_d_trail_10():
    """K-P3 13/10: default 15% -> 10% (bukti A/B OOS di docstring)."""
    assert RegimeConfig().d_trail_pct == 10.0


def test_trail10_exit_pada_retrace_17pct():
    """K-P4 13/10: fill DI LEVEL trail (1.215), bukan harga close bar (1.12)."""
    _, buys, sells = run(RegimeConfig(), path_retrace_17pct())
    assert len(buys) == 1 and buys[0].regime == "D_MIGRATED", buys
    assert len(sells) == 1, sells
    assert "trailing 10% dari peak" in sells[0].msg, sells[0].msg
    assert abs(sells[0].price - 1.215) < 1e-9, sells[0].price
    assert abs(sells[0].outcome_pct - 21.5) < 1e-6, sells[0].outcome_pct


def test_diskriminator_trail15_tidak_kena_di_low_1_18():
    """15% TIDAK exit di path ini -> membuktikan 10% memang mengubah perilaku."""
    _, buys, sells = run(replace(RegimeConfig(), d_trail_pct=15.0), path_low_1_18())
    assert len(buys) == 1 and sells == [], (buys, sells)


def test_trail10_kena_di_low_1_18():
    _, _buys, sells = run(RegimeConfig(), path_low_1_18())
    assert len(sells) == 1, sells
    assert "trailing 10% dari peak" in sells[0].msg, sells[0].msg
    assert abs(sells[0].price - 1.215) < 1e-9, sells[0].price
