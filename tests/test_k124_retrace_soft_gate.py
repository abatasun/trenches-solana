# -*- coding: utf-8 -*-
"""K124 test — soft gate retrace lane C (ret<65% → size ½ tier).

OOS (26/10, _k124h_final_oos.py + walk-forward bulanan, usd riil):
  split median 12/09: S1 delta +2.054$, S2 delta +2.571$ (kedua sisi membaik)
  Sept (n=312): full -13.730$ → soft -8.488$ (delta +5.242$)
  Okt (n=12): full +1.233$ → soft +616$ (delta -617$ — winner Okt justru
  retrace dangkal; n kecil, dikorbankan demi potensi +5k di rezim sepi)
Gate = RESIZE, bukan blok → frekuensi entry & data observasi utuh.
Rollback: retrace_soft_gate=False + restart.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime.engine import retrace_soft_factor


def test_ret65_full_size():
    assert retrace_soft_factor(65.0, thr=65.0) == 1.0
    assert retrace_soft_factor(80.0, thr=65.0) == 1.0


def test_ret_dangkal_half():
    assert retrace_soft_factor(64.9, thr=65.0) == 0.5
    assert retrace_soft_factor(36.0, thr=65.0) == 0.5


def test_ret_none_fail_open():
    """retrace tak terukur → full size (fail-open, jangan blok data)."""
    assert retrace_soft_factor(None, thr=65.0) == 1.0


def test_threshold_param():
    assert retrace_soft_factor(50.0, thr=55.0) == 0.5
    assert retrace_soft_factor(55.0, thr=55.0) == 1.0
