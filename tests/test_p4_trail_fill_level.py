# -*- coding: utf-8 -*-
"""[K-P4 13/10] Exit trailing = intra-bar + fill DI LEVEL (dulu: close bar 4 jam).

Bukti A/B path-sama (tools/trail_ab_replay.py, freeze logs/_replay_freeze_konsol13.json,
split OOS 01/10, trail 10%, envelope SL -20%/TP +40%, n=174; 270 dilewati 'bar tak layak'):

    fill close (semantik lama) : ALL -$8.632,8   (Sep -$7.227,8 / Okt -$1.405,0)
    fill level (K-P4)          : ALL +$22.713,8  (Sep +$20.996,7 / Okt +$1.717,1)
    delta                      : +$31.346,6      (positif di KEDUA jendela)
    per lane Okt: D_MIGRATED -$1.207,9 -> +$1.405,4

Laporan: logs/archive/oos_ab_test_wr_pf_20261013.md
Caveat: 'level' = batas optimis nol-latensi. Di live, harga jurnal tetap ditimpa harga
LIVE asli (K13b) dan watcher K85 (180 s) tetap menjadi jalur real-time — jadi realisasi
yang diharapkan lebih kecil dari angka Δ di atas, tapi arah & konsistensi per-lane jelas.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from regime.base import ExitOnlyStrategy, OpenPosition   # noqa: E402
from regime.config import RegimeConfig                   # noqa: E402
from regime.state import Bar4H                           # noqa: E402
from regime.strategies_bd import MigratedStrategy        # noqa: E402

T0 = 1_800_000_000.0


def bar(i, o, h, l, c):
    return Bar4H(ts=T0 + i * 14400.0, open=o, high=h, low=l, close=c, volume=100.0)


def test_exitonly_kena_wick_di_atas_level():
    """low menembus level tapi CLOSE di atas level → tetap exit (intra-bar), fill = level."""
    c = RegimeConfig()
    s = ExitOnlyStrategy(c, "0xabc", "TST", 1000.0)
    s.regime = "D_MIGRATED"
    s.pos = OpenPosition(price=1.0, ts=0.0, sl_px=0.80, trail_pct=0.10, trail_peak=1.0,
                         bars=0, max_bars=42)
    s.on_bar(bar(0, 1.00, 1.30, 0.99, 1.25))          # peak 1.30 → level 1.17
    ev = s.on_bar(bar(1, 1.25, 1.28, 1.10, 1.25))     # low 1.10 ≤ 1.17, close 1.25 > 1.17
    assert ev is not None and ev.kind == "SELL", ev
    assert "trailing 10% dari peak" in ev.msg
    assert ev.price == pytest.approx(1.17), ev.price          # fill di level, BUKAN close
    assert ev.outcome_pct == pytest.approx(17.0)


def test_migrated_kena_wick_di_atas_level():
    cfg = RegimeConfig()
    s = MigratedStrategy(cfg, "0x" + "ab" * 8, "AAA", 1000.0)
    path = [bar(0, 1.00, 1.02, 0.99, 1.00), bar(1, 1.00, 1.02, 0.99, 1.00),
            bar(2, 1.00, 1.02, 0.99, 1.00), bar(3, 1.00, 1.02, 0.99, 1.00),
            bar(4, 1.00, 1.35, 0.99, 1.34), bar(5, 1.34, 1.36, 1.20, 1.35)]
    evs = [e for e in (s.on_bar(b) for b in path) if e]
    sells = [e for e in evs if e.kind == "SELL"]
    assert len(sells) == 1, evs
    assert sells[0].price == pytest.approx(1.35 * 0.90)        # level 10%, bukan close 1.35
    assert "trailing 10% dari peak" in sells[0].msg


def test_tanpa_menembus_level_tidak_exit():
    c = RegimeConfig()
    s = ExitOnlyStrategy(c, "0xabc", "TST", 1000.0)
    s.regime = "D_MIGRATED"
    s.pos = OpenPosition(price=1.0, ts=0.0, sl_px=0.80, trail_pct=0.10, trail_peak=1.0,
                         bars=0, max_bars=42)
    s.on_bar(bar(0, 1.00, 1.30, 0.99, 1.25))
    assert s.on_bar(bar(1, 1.25, 1.30, 1.20, 1.25)) is None    # low 1.20 > level 1.17
    assert s.pos is not None
