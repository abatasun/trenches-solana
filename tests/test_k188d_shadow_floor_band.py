# -*- coding: utf-8 -*-
"""[K188d 27/11] Test band shadow-floor-alt per network (Solana vs Robinhood).

Kontrak: band RH TIDAK berubah (mc>=100k & liq>=50k); band Solana baru
(mc>=20k & liq>=10k), dan keduanya tetap hanya mencatat mcap < floor 500k.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from regime import shadow_floor_alt as SFA          # noqa: E402
from regime.config import RegimeConfig              # noqa: E402


class _St:
    def __init__(self, mcap, liq, px=1e-6):
        self.mcap_usd = mcap
        self.liquidity_usd = liq
        self.last_px = px
        self.bars_4h = []


@pytest.fixture(autouse=True)
def _isolasi(monkeypatch, tmp_path):
    SFA.TRACK.clear()
    monkeypatch.setattr(SFA, "PATH", tmp_path / "shadow_floor_alt.jsonl")


def _obs(cfg, mcap, liq, tok="tokA"):
    return SFA.observe_blocked_alt(cfg, _St(mcap, liq), tok, "SYM",
                                   "C_POSTPUMP", 1.2, 0.0, ev_price=1e-6)


def test_band_solana_menangkap_mcap_kecil():
    row = _obs(RegimeConfig(network="solana"), 60_000, 15_000)
    assert row is not None
    assert row["network"] == "solana"
    assert row["band_mcap_min"] == 20_000
    assert row["band_liq_min"] == 10_000


def test_band_robinhood_tidak_berubah_untuk_input_sama():
    assert _obs(RegimeConfig(network="robinhood"), 60_000, 15_000) is None


def test_robinhood_masih_catat_band_lama():
    row = _obs(RegimeConfig(network="robinhood"), 150_000, 60_000)
    assert row is not None
    assert row["band_mcap_min"] == 100_000
    assert row["band_liq_min"] == 50_000


def test_robinhood_liq_di_bawah_50k_tetap_ditolak():
    assert _obs(RegimeConfig(network="robinhood"), 150_000, 40_000) is None


def test_solana_di_bawah_band_baru_tetap_ditolak():
    assert _obs(RegimeConfig(network="solana"), 15_000, 15_000) is None


def test_solana_liq_di_bawah_band_baru_tetap_ditolak():
    assert _obs(RegimeConfig(network="solana"), 60_000, 5_000) is None


def test_di_atas_floor_bukan_kasus_floor():
    assert _obs(RegimeConfig(network="solana"), 600_000, 80_000) is None
    assert _obs(RegimeConfig(network="robinhood"), 600_000, 80_000) is None


def test_flag_off_tidak_mencatat():
    cfg = RegimeConfig(network="solana", shadow_floor_alt_enabled=False)
    assert _obs(cfg, 60_000, 15_000) is None


def test_track_dedup_per_token():
    cfg = RegimeConfig(network="solana")
    assert _obs(cfg, 60_000, 15_000, tok="tokDup") is not None
    assert _obs(cfg, 60_000, 15_000, tok="tokDup") is None


def test_fail_open_st_rusak_tidak_raise():
    cfg = RegimeConfig(network="solana")

    class _Rusak:
        mcap_usd = "bukan-angka"
        liquidity_usd = None
        last_px = None
        bars_4h = None

    assert SFA.observe_blocked_alt(cfg, _Rusak(), "tokX", "S", "R", None, None) is None
