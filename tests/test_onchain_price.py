# -*- coding: utf-8 -*-
"""C2 (10/10) — `regime.onchain_price`: resolver pool v3/v4 -> harga USD + dev%.

Tes ini memakai fixture hasil baca nyata 4663 (`tests/fixtures/onchain_4663_c2_20261010.json`)
yang dibuat oleh probe TERPISAH (`c2_probe_fixture.py`): modul produksi harus
mereproduksi angkanya — jadi ini silang-cek dua implementasi, bukan tes yang
mengulang rumus yang sama. OFFLINE: tanpa RPC.
"""
import json
from decimal import Decimal
from pathlib import Path

import pytest

from regime import money
from regime.abi import selector
from regime.onchain_price import (STATEVIEW, ZERO, PriceCache, classify_quote,
                                  price_from_pool, px_base_in_quote, read_pool_price,
                                  resolve_kind, slot0_words, tick_crosscheck)

FIX = json.loads((Path(__file__).parent / "fixtures" / "onchain_4663_c2_20261010.json")
                 .read_text(encoding="utf-8"))
OBS = [o for o in FIX["obs"] if o.get("px_usd")]
ETH_USD = Decimal(FIX["eth_usd_from_ds"])
G4 = selector("getSlot0(bytes32)")
S0 = selector("slot0()")
T0 = selector("token0()")


def w(x):
    return format(x & (2 ** 256 - 1), "064x")


def pack(*vals):
    return "0x" + "".join(w(v) for v in vals)


class FakeView:
    def __init__(self, mapping, block_number=None):
        self.m = {(a.lower(), s.lower()): v for (a, s), v in mapping.items()}
        self.calls = []
        self.block_number = block_number

    def eth_call(self, to, data):
        self.calls.append((to.lower(), data[:10].lower()))
        return self.m.get((to.lower(), data[:10].lower()), "0x")


def view_for(o, n_slot0=1):
    m = {}
    if o["kind"] == "v4":
        m[(STATEVIEW, G4)] = pack(int(o["sqrtPriceX96"]), o["tick"], 0)
    else:
        m[(o["pool"], S0)] = pack(int(o["sqrtPriceX96"]), o["tick"], 0, 0, 0, 0, 0)
        m[(o["pool"], T0)] = "0x" + w(0)[24:] + o["token0"][2:]
    return FakeView(m, block_number=FIX["block"])


# ---------- resolver ----------
def test_resolve_kind_v4_dan_v3():
    assert resolve_kind("0x" + "a" * 64) == "v4"
    assert resolve_kind("0x" + "b" * 40) == "v3"
    assert resolve_kind("0x" + "A" * 64) == "v4"          # case-insensitive


def test_resolve_kind_panjang_salah_ditolak():
    for bad in ("", "0x" + "a" * 62, "0x" + "a" * 42, "abc", None):
        with pytest.raises(ValueError):
            resolve_kind(bad)


def test_slot0_words_memotong_word_pertama_dan_kedua():
    raw = pack(116625199867049842269604424024031, 145895, 0)
    sqrt, tick, lp = slot0_words(raw)
    assert sqrt == 116625199867049842269604424024031 and tick == 145895 and lp == 0


def test_slot0_words_tick_negatif_dibaca_signed():
    sqrt, tick, _ = slot0_words(pack(1, -887272, 0))
    assert tick == -887272


def test_slot0_words_balasan_kosong_ditolak():
    for bad in ("0x", "", None):
        with pytest.raises(ValueError):
            slot0_words(bad)


# ---------- sifat matematis ----------
def test_px_base_in_quote_inversi_konsisten():
    p_raw = Decimal("2166833.96532387881302693499746285185906724833536656048594184")
    c0 = px_base_in_quote(p_raw, 18, 18, True)
    c1 = px_base_in_quote(p_raw, 18, 18, False)
    assert abs(c1 - 1 / c0) < Decimal(1) / (10 ** 30)


def test_classify_quote():
    assert classify_quote(ZERO) == "eth"
    assert classify_quote("0x0bd7d308f8e1639fab988df18a8011f41eacad73") == "eth"
    assert classify_quote("0x5fc5360d0400a0fd4f2af552add042d716f1d168") == "usdg"
    assert classify_quote("0x1111111111111111111111111111111111111111") == "other"


# ---------- angka keras dari fixture (uji anti-kolusi) ----------
def test_angka_keras_obs_d421141b():
    """Nilai ditulis manual dari fixture probe (bukan dihitung ulang oleh modul)."""
    o = [x for x in OBS if x["token"].startswith("0xd421141b")][0]
    d = price_from_pool(int(o["sqrtPriceX96"]), o["tick"], 18, 18, False, ETH_USD, "eth")
    exp = Decimal("0.001148606695219488414709948299778907437591815471348")
    tol = exp * Decimal("1e-15")
    assert abs(d["px_usd"] - exp) < tol
    assert money.price_ok(d["px_usd"], o["ds_px"], "2.0") is True


# ---------- fixture-driven ----------
@pytest.mark.parametrize("o", OBS, ids=lambda o: o["token"][:10])
def test_reproduksi_fixture_semua_obs(o):
    v = view_for(o)
    r = read_pool_price(v, pool=o["pool"], base_token=o["token"],
                        quote_addr=o["ds_quote"], dec_base=o["dec_base"],
                        dec_quote=o["dec_quote"], anchor_eth_usd=ETH_USD)
    exp = Decimal(o["px_usd"])
    assert abs(r["px_usd"] - exp) / exp < Decimal("1e-20")          # identik dgn probe
    assert r["kind"] == o["kind"]
    assert r["base_is_c0"] is o["base_is_c0"]
    assert r["quote_kind"] == o["quote_kind"]
    assert r["block"] == FIX["block"]
    dev_now = money.dev_pct(r["px_usd"], o["ds_px"])
    assert abs(dev_now - Decimal(o["dev_pct"])) < Decimal("1e-12")
    assert money.price_ok(r["px_usd"], o["ds_px"], "2.0") is True   # semua < 0,5 %


@pytest.mark.parametrize("o", OBS, ids=lambda o: o["token"][:10])
def test_dua_jalur_harga_sepakat_dalam_1_tick(o):
    tc = tick_crosscheck(int(o["sqrtPriceX96"]), o["tick"], o["dec_base"],
                         o["dec_quote"], o["base_is_c0"])
    assert tc["ok"] is True
    assert abs(tc["dev_pct"]) <= Decimal("0.05")                    # ~≤ 5x 1 tick


# ---------- fail-closed ----------
def test_anchor_eth_hilang_harga_none():
    d = price_from_pool(116625199867049842269604424024031, 145895, 18, 18, False, None, "eth")
    assert d["px_usd"] is None
    assert money.price_ok(d["px_usd"], "0.001153", "2.0") is False


def test_quote_tak_dikenal_harga_none():
    d = price_from_pool(116625199867049842269604424024031, 145895, 18, 18, False, ETH_USD, "other")
    assert d["px_usd"] is None and money.price_ok(d["px_usd"], "0.001", "2.0") is False


def test_slot0_kosong_dari_view_melempar():
    v = FakeView({}, block_number=1)
    with pytest.raises(ValueError):
        read_pool_price(v, pool="0x" + "a" * 64, base_token="0x" + "b" * 40,
                        quote_addr=ZERO, dec_base=18, dec_quote=18, anchor_eth_usd=ETH_USD)


# ---------- v3 pakai token0() ----------
def test_v3_memakai_token0_untuk_orientasi():
    o = [x for x in OBS if x["kind"] == "v3"][0]
    v = view_for(o)
    r = read_pool_price(v, pool=o["pool"], base_token=o["token"], quote_addr=o["ds_quote"],
                        dec_base=o["dec_base"], dec_quote=o["dec_quote"], anchor_eth_usd=ETH_USD)
    assert (o["pool"].lower(), T0.lower()) in [(a, b) for a, b in v.calls]
    assert r["base_is_c0"] == (o["token0"].lower() == o["token"].lower())


# ---------- cache TTL ----------
def test_cache_ttl_15s_menghindari_baca_ulang():
    o = OBS[0]
    clk = {"t": 1000.0}
    cache = PriceCache(ttl_s=15.0, clock=lambda: clk["t"])
    v = view_for(o)
    a = read_pool_price(v, pool=o["pool"], base_token=o["token"], quote_addr=o["ds_quote"],
                        dec_base=o["dec_base"], dec_quote=o["dec_quote"],
                        anchor_eth_usd=ETH_USD, cache=cache)
    n1 = len(v.calls)
    b = read_pool_price(v, pool=o["pool"], base_token=o["token"], quote_addr=o["ds_quote"],
                        dec_base=o["dec_base"], dec_quote=o["dec_quote"],
                        anchor_eth_usd=ETH_USD, cache=cache)
    assert len(v.calls) == n1 and b["cache_hit"] is True and a["cache_hit"] is False
    clk["t"] = 1020.0
    read_pool_price(v, pool=o["pool"], base_token=o["token"], quote_addr=o["ds_quote"],
                    dec_base=o["dec_base"], dec_quote=o["dec_quote"],
                    anchor_eth_usd=ETH_USD, cache=cache)
    assert len(v.calls) > n1                                       # kedaluwarsa -> baca lagi


def test_pricecache_get_put_dasar():
    c = PriceCache(ttl_s=10.0, clock=lambda: 0.0)
    c.put("k", {"v": 1})
    assert c.get("k") == {"v": 1}
    assert c.get("tidak-ada") is None
