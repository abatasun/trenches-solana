"""Tests onchain_candles — agregasi bar 4h + kontrak fail-open (tanpa jaringan)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src"))

from regime.onchain_candles import build_bars, _log_ts, onchain_bars


def _pt(ts, px, usd):
    return (ts, px, usd)


def test_build_bars_buckets_4h_and_ohlc():
    # 2 candle beda bucket (4h = 14400s), ts anchor 4h-aligned
    b0 = 1794643200  # aligned 4h
    pts = [_pt(b0 + 60, 0.03, 100.0), _pt(b0 + 120, 0.031, 50.0),
           _pt(b0 + 60, 0.029, 20.0),
           _pt(b0 + 14400 + 60, 0.04, 10.0)]
    bars = build_bars(pts)
    assert len(bars) == 2
    first, second = bars
    assert first[0] == b0
    assert first[1] == 0.03            # open = first px in bucket
    assert first[2] == 0.031           # high
    assert first[3] == 0.029           # low
    assert first[4] == 0.029           # close = last px in bucket (input order)
    assert abs(first[5] - 170.0) < 1e-6
    assert second[0] == b0 + 14400


def test_build_bars_empty():
    assert build_bars([]) == []


def test_log_ts_hex_and_decimal():
    assert _log_ts({"blockTimestamp": "0x6af8508b"}) == 0x6AF8508B
    assert _log_ts({"blockTimestamp": 100}) == 100
    assert _log_ts({"blockTimestamp": None}) == 0
    assert _log_ts({}) == 0
    assert _log_ts({"blockTimestamp": "bukan-hex"}) == 0


def test_onchain_bars_failopen_no_client():
    """Fail-open: client rusak → [] (bukan exception)."""

    class _Boom:
        def call(self, *a, **k):
            raise RuntimeError("hop mati")

    assert onchain_bars(_Boom(), "0xpool", "v4", "0xbase", "0xquote",
                        18, 18, 1, base_is_c0=True) == []


def test_onchain_bars_failopen_zero_quote_usd():
    """Quote USD 0/tidak terbaca → [] tanpa panggil RPC sama sekali."""

    class _NoCall:
        def call(self, *a, **k):  # pragma: no cover — harus tak pernah dipanggil
            raise AssertionError("tidak boleh call RPC saat quote_usd kosong")

    assert onchain_bars(_NoCall(), "0xpool", "v4", "0xbase", "0xquote",
                        18, 18, 1, base_is_c0=False) == []
