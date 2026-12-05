# -*- coding: utf-8 -*-
"""[K-P3 13/10] Trail 15%->10% (config) + penyamaan trail posisi BERJALAN.

Bukti A/B (tools/trail_ab_replay.py, path bar SAMA, OOS split 01/10):
  15% vs 10% -> ALL Δ+$8.530 p=0,000 (Sep +6.177 / Okt +2.353)
  tetap menang saat fill dipaksa `close` (Δ+$3.846 p=0,003).
Laporan: logs/archive/oos_ab_test_wr_pf_20261013.md

Celah yang ditutup: posisi hasil RESTORE memakai trail_pct BEKU dari state
(0,20/0,15) — jalur bar 4 jam sudah pakai cfg, watcher K85 (intra-bar) tidak,
jadi dua jalur exit tidak sinkron dan perubahan cfg tak berlaku penuh.
"""
from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from regime.base import (ExitOnlyStrategy, OpenPosition, lane_trail_pct,  # noqa: E402
                         refresh_lane_trail)
from regime.config import RegimeConfig  # noqa: E402
from regime.state import Bar4H  # noqa: E402


def test_config_trail_semua_lane_10():
    c = RegimeConfig()
    assert c.d_trail_pct == 10.0
    assert c.mom_trail_pct == 10.0
    assert c.c_trail_pct == 10.0


def test_lane_trail_pct_mapping():
    c = RegimeConfig()
    # [sync TR8 25/11] d_trail8_promoted=True → lane D efektif 8% (overlay promosi)
    assert lane_trail_pct(c, "D_MIGRATED") == 8.0
    assert lane_trail_pct(c, "B_MOMENTUM") == 10.0
    assert lane_trail_pct(c, "C_POSTPUMP") == 10.0
    assert lane_trail_pct(c, "A_EARLY") is None
    assert lane_trail_pct(c, "EXIT_ONLY") is None


def test_refresh_idempoten_dan_menyentuh_trail_saja():
    c = RegimeConfig()
    pos = OpenPosition(price=1.0, ts=0.0, sl_px=0.8, trail_pct=0.20, trail_peak=1.5,
                       bars=3, mfe_pct=50.0)
    assert refresh_lane_trail(c, pos, "D_MIGRATED") is True
    assert pos.trail_pct == pytest.approx(0.08)   # [sync TR8] lane D = 8%
    assert pos.sl_px == pytest.approx(0.8)          # tak disentuh
    assert pos.trail_peak == pytest.approx(1.5)     # tak disentuh
    assert pos.mfe_pct == pytest.approx(50.0)
    assert refresh_lane_trail(c, pos, "D_MIGRATED") is False  # idempoten
    assert refresh_lane_trail(c, None, "D_MIGRATED") is False
    assert refresh_lane_trail(c, pos, "A_EARLY") is False      # lane tanpa trail


def test_exitonly_pakai_trail_cfg_setelah_refresh():
    """Posisi warisan 0,20 (beku) → setelah refresh 0,10: exit retrace nyata memakai 10%."""
    c = RegimeConfig()
    s = ExitOnlyStrategy(c, "0xabc", "TST", 1000.0)
    s.regime = "D_MIGRATED"
    s.pos = OpenPosition(price=1.0, ts=0.0, sl_px=0.8, trail_pct=0.20, trail_peak=1.0,
                         bars=0, max_bars=42)
    assert refresh_lane_trail(c, s.pos, "D_MIGRATED") is True
    # bar 1: peak naik ke 1,30 (trail 8% → 1,196 ; MFE 30% ≥ 8% → cut-loss K50 dilewati)
    ev = s.on_bar(Bar4H(0, 1.00, 1.30, 0.99, 1.25, 0.0))
    assert ev is None
    # bar 2: close 1,10 < 1,196 → exit trail 8% (semantik fill = close, pra-K-P4)
    ev = s.on_bar(Bar4H(14400, 1.25, 1.28, 1.05, 1.10, 0.0))
    assert ev is not None and ev.kind == "SELL"
    assert "trailing 8% dari peak" in ev.msg
    # trail 20% (nilai beku lama) TIDAK kena di bar ini: 1,30*0,8 = 1,04 < close 1,10
    s2 = ExitOnlyStrategy(replace(c, d_trail_pct=20.0), "0xabc", "TST", 1000.0)
    s2.regime = "D_MIGRATED"
    s2.pos = OpenPosition(price=1.0, ts=0.0, sl_px=0.8, trail_pct=0.20, trail_peak=1.0,
                          bars=0, max_bars=42)
    s2.on_bar(Bar4H(0, 1.00, 1.30, 0.99, 1.25, 0.0))
    assert s2.on_bar(Bar4H(14400, 1.25, 1.28, 1.05, 1.10, 0.0)) is None
