# -*- coding: utf-8 -*-
"""C1 (10/10) — aritmetika uang EXACT untuk lane regime.

Prinsip (konsep user): uang/token tidak dihitung dengan float. Harga dan nominal
lewat Decimal; unit raw lewat int. Dua jalur harga independen harus SEPAKAT:
  (a) sqrtPriceX96   -> P_raw = (sqrt/2^96)^2
  (b) tick           -> P_raw = 1.0001^tick
Selisih keduanya + selisih lawan nilai on-chain terekam (fixture) diuji di sini.

Fixture = hasil baca nyata 4663 (block 84.598.851), lihat
tests/fixtures/onchain_4663_probe_20261010.json — tes ini OFFLINE (tanpa RPC).
"""
import json
import os
import sys
from decimal import Decimal, ROUND_HALF_EVEN, getcontext

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import money as M

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "onchain_4663_probe_20261010.json")


def _obs_valid():
    """Observasi dengan sqrtPriceX96 + tick (baris err dilewati)."""
    data = json.load(open(FIX, encoding="utf-8"))
    return [o for o in data["obs"] if o.get("sqrtPriceX96") and o.get("tick") is not None]


# ═════════ decimals: validasi keras ═════════
def test_validate_decimals_terima_1_sampai_36():
    for d in (1, 6, 8, 18, 36):
        assert M.validate_decimals(d) == d


@pytest.mark.parametrize("buruk", [0, -1, 37, 255, None, "18"])
def test_validate_decimals_tolak_diluar_rentang(buruk):
    """0 ditolak: hasil eth_call ke kontrak non-ERC20 mengembalikan 0 -> junk."""
    with pytest.raises(ValueError):
        M.validate_decimals(buruk)


# ═════════ unit raw (int) <-> manusia (Decimal) ═════════
def test_to_units_exact_tanpa_float():
    assert M.to_units(Decimal("0.1"), 18) == 100000000000000000
    assert M.to_units(Decimal("1"), 18) == 10**18
    assert M.to_units(1000, 6) == 1000000000
    assert isinstance(M.to_units(Decimal("1.5"), 8), int)


def test_from_units_roundtrip():
    for d in (6, 8, 18):
        assert M.from_units(M.to_units(Decimal("123.456789"), d), d) == Decimal("123.456789")


def test_to_units_tolak_pecahan_yang_tak_bisa_diwakili():
    """1e-19 pada 18 desimal = hilang nilai -> harus gagal, bukan dibulatkan diam-diam."""
    with pytest.raises(ValueError):
        M.to_units(Decimal("0.0000000000000000001"), 18)
    assert M.to_units(Decimal("0.0000000000000000001"), 18, rounding=ROUND_HALF_EVEN) == 0


# ═════════ dua jalur harga harus sepakat (prinsip: jangan satu metode) ═════════
def test_sqrt_price_dan_tick_sepakat_pada_data_nyata():
    obs = _obs_valid()
    assert len(obs) >= 4, "fixture harus punya >=4 observasi valid"
    for o in obs:
        sp = int(o["sqrtPriceX96"])
        tick = int(o["tick"])
        p_sqrt = M.sqrt_price_to_price(sp, 18, 18)
        p_tick = M.price_from_tick(tick, 18, 18)
        dev = M.dev_pct(p_sqrt, p_tick)
        assert dev is not None
        # `tick` di Uniswap = FLOOR(log_1.0001 harga) -> dua jalur ini hanya bisa
        # sepakat sampai 1 tick = 0,01% relatif. Di luar itu = harga salah baca.
        assert abs(dev) < Decimal("0.0101"), f"{o['token']} dev={dev}% (sqrt={p_sqrt} tick={p_tick})"


def test_sqrt_price_cocok_dengan_nilai_onchain_terekam():
    """px01_raw di fixture = jawaban kontrak; hitungan kita harus sama (rel < 1e-12)."""
    for o in _obs_valid():
        p = M.sqrt_price_to_price(int(o["sqrtPriceX96"]), 18, 18)
        rec = Decimal(o["px01_raw"])
        dev = M.dev_pct(rec, p)
        assert abs(dev) < Decimal("0.0000000001"), f"{o['token']} dev={dev}%"


def test_arah_harga_ikut_desimal():
    """sqrt = 2^96 -> P_raw = 1; C0 18 des, C1 6 des -> 1 C0 = 10^12 C1."""
    one = 2**96
    assert M.sqrt_price_to_price(one, 18, 6) == Decimal(10) ** 12
    assert M.sqrt_price_to_price(one, 6, 18) == Decimal(10) ** -12
    assert M.raw_price_from_sqrt(one) == 1


# ═════════ dev + gate fail-closed ═════════
def test_dev_pct_none_aman():
    assert M.dev_pct(None, Decimal(1)) is None
    assert M.dev_pct(Decimal(1), None) is None
    assert M.dev_pct(Decimal(0), Decimal(1)) is None


def test_gate_fail_closed():
    assert M.price_ok(None, Decimal("1.0"), 2) is False
    assert M.price_ok(Decimal("1.0"), None, 2) is False
    assert M.price_ok(Decimal("0"), Decimal("1.0"), 2) is False
    assert M.price_ok(Decimal("1.0"), Decimal("1.019"), 2) is True
    assert M.price_ok(Decimal("1.0"), Decimal("1.021"), 2) is False
    assert M.price_ok(Decimal("1.0"), Decimal("0.98"), 2) is True


# ═════════ USD: anchor quote + nilai posisi ═════════
def test_usd_price_dan_amount_usd():
    eth_usd = Decimal("2486.51")
    px_eth_per_tok = Decimal("0.0004104")
    assert M.usd_price(px_eth_per_tok, eth_usd) == px_eth_per_tok * eth_usd
    px_usd = M.usd_price(px_eth_per_tok, eth_usd)
    assert M.amount_usd(M.to_units(Decimal("1000"), 18), 18, px_usd) == Decimal("1000") * px_usd


# ═════════ higiene: tidak bocorkan float, tidak ubah konteks global ═════════
def test_keluaran_bukan_float():
    for v in (M.sqrt_price_to_price(2**96, 18, 18), M.price_from_tick(167731, 18, 18),
              M.dev_pct(Decimal(1), Decimal(2)), M.from_units(10**18, 18)):
        assert isinstance(v, Decimal), type(v)
        assert not isinstance(v, float)


def test_konteks_decimal_global_tidak_diubah():
    before = getcontext().prec
    M.price_from_tick(167731, 18, 18)
    M.sqrt_price_to_price(111255429668337659788530972575411, 18, 18)
    assert getcontext().prec == before == 28
