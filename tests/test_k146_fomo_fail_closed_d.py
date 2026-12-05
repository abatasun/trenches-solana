# -*- coding: utf-8 -*-
"""K146 test (05/11) — fail-closed band fomo utk lane D SAJA.

Bukti kohort dh-KOSONG eksekusi riil post-K99 (usd riil KOREKSI, split
median-ts per lane): D S1 n=57 -$1.090 & S2 n=55 -$2.035 → OOS-positif
kedua sisi (total D -$3.124). B (S2 +$9) & C (S2 +$358) TIDAK OOS-positif
+ coverage Δh rendah (B 50% kosong, C 28% post-K109) → tetap fail-open.
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.base import Event
from regime.config import RegimeConfig

_SRC = open(os.path.join(os.path.dirname(__file__), "..", "src",
                         "regime", "engine.py"), encoding="utf-8").read()


def _ev(kind="BUY", regime="D_MIGRATED", price=1.0):
    return Event(kind=kind, price=price, usd=1000.0, regime=regime, msg="t")


def test_d_fail_closed_blocks_when_delta_none():
    """D + Δh KOSONG + fail_closed → SKIP (kohort kosong D -$3.124 OOS)."""
    out = engine._apply_c_fomo_gate(_ev(), None, all_regimes=True, fail_closed=True)
    assert out.kind == "NOTE" and "K146" in out.msg, out


def test_d_fail_open_when_flag_off():
    """D + Δh KOSONG + fail_closed=False → lolos (rollback 1 flag)."""
    out = engine._apply_c_fomo_gate(_ev(), None, all_regimes=True, fail_closed=False)
    assert out.kind == "BUY", out


def test_c_b_stay_fail_open():
    """C/B + Δh KOSONG → tetap lolos (TIDAK OOS-positif, coverage rendah)."""
    assert engine._apply_c_fomo_gate(_ev(regime="C_POSTPUMP"), None,
                                     all_regimes=True).kind == "BUY"
    assert engine._apply_c_fomo_gate(_ev(regime="B_MOMENTUM"), None,
                                     all_regimes=True).kind == "BUY"


def test_d_band_behavior_unchanged_when_delta_filled():
    """Δh terisi: perilaku band D sama persis dgn sebelum K146."""
    assert engine._apply_c_fomo_gate(_ev(), 150.0, all_regimes=True,
                                     fail_closed=True).kind == "NOTE"   # fomo
    assert engine._apply_c_fomo_gate(_ev(), -150.0, all_regimes=True,
                                     fail_closed=True).kind == "NOTE"   # K44 tumpah
    assert engine._apply_c_fomo_gate(_ev(), 50.0, all_regimes=True,
                                     fail_closed=True).kind == "BUY"    # dalam band


def test_sell_untouched():
    """Exit D tidak tersentuh gate (hanya entry)."""
    assert engine._apply_c_fomo_gate(_ev(kind="SELL"), None,
                                     all_regimes=True, fail_closed=True).kind == "SELL"


def test_config_flag_default_on():
    """Flag K146 ada & default True (gate menyala saat entry D nyala — pola K136)."""
    assert RegimeConfig().fomo_band_fail_closed_d is True


def test_callsite_wiring_d_only():
    """Wiring statis: call-site menghitung fail_closed hanya utk D_MIGRATED.

    pola safety-gate-ordering: kunci sumber — assert parameter fail_closed
    terikat regime D + flag config di call-site TUNGGAL (engine.py:3736)."""
    hits = re.findall(r"fail_closed=\(ev\.regime == \"D_MIGRATED\" and", _SRC)
    assert len(hits) == 1, f"call-site fail_closed harus tepat 1, dapat {len(hits)}"
    assert "fomo_band_fail_closed_d" in _SRC
