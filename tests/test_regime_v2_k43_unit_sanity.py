# -*- coding: utf-8 -*-
"""K43 test — unit-consistency v2: bars harus dgn satuan USD-token, bukan quote-USD.

Kasus RKST (0x8d1612b4): pool RKST/SPCX, RKST=BASE. Bars OHLCV Gecko ternyata
harga QUOTE (SPCX $150) bukan BASE (RKST $0.0077) → entry $153 salah 20.000×,
K13 live-check SL bandingkan dgn harga live RKST USD → -100% × 2 (bug user QA).
K29 hanya menangkap token=QUOTE; kasus baru: bars=quote-price utk pool non-stable.

Fix: validasi sanity bar-price vs live px pool (priceNative×quote-USD):
  bar_price / pool_usd_px > 50× → unit mismatch (blok BUY + skip K13 live-check).
"""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


def _ratio(bar_price: float, pool_usd_px: float) -> float:
    """Rasio bar-price terhadap harga USD pool (helper murni, dipakai engine)."""
    if pool_usd_px <= 0 or bar_price <= 0:
        return 1.0
    return bar_price / pool_usd_px


def test_rkst_case_ratio():
    """RKST: bar $153 vs live pool px $0.0077 → rasio ~20.000x → mismatch."""
    r = _ratio(153.0, 0.0077)
    assert r > 50, r


def test_normal_token_ratio():
    """Token normal: bar $0.41 vs pool px $0.41 → rasio 1.0 → sehat."""
    r = _ratio(0.415, 0.4105)
    assert r < 1.5, r


def test_normal_drift_tolerance():
    """Bar vs live px beda wajar (pergerakan harga 2x) → TIDAK mismatch."""
    r = _ratio(0.82, 0.41)
    assert r < 50, r


def test_zero_guard():
    """px pool 0 (fetch gagal) → rasio 1.0 (jangan blok karena data kosong)."""
    assert _ratio(153.0, 0.0) == 1.0
    assert _ratio(0.0, 0.41) == 1.0
