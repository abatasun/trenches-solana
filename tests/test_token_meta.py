# -*- coding: utf-8 -*-
"""C2 (10/10) — `regime.token_meta`: decimals + symbol name-token 4663.

Konteks nyata yang diuji (temuan probe):
  * sebagian token 4663 punya `symbol()` bertipe **bytes32** (non-standar),
  * `decimals()` ke alamat non-ERC20 (mis. native `0x0`) mengembalikan **0x kosong**,
  * `decimals()=0` harus **ditolak**, bukan dianggap "0 desimal".
"""
import json

import pytest

from regime import money
from regime.abi import selector
from regime.token_meta import (TokenMeta, TokenMetaCache, decode_string_result,
                              fetch_decimals, fetch_symbol, fetch_token_meta)

ADDR = "0x1111111111111111111111111111111111111111"
SYM = selector("symbol()")
DEC = selector("decimals()")
NAME = selector("name()")


def w(x):
    return format(x & (2 ** 256 - 1), "064x")


def dyn_str(s):
    b = s.encode()
    return "0x" + w(32) + w(len(b)) + b.hex().ljust(64, "0")


def b32(s):
    return "0x" + s.encode().hex().ljust(64, "0")


class FakeView:
    def __init__(self, mapping, block_number=84610547):
        self.m = {(a.lower(), s.lower()): v for (a, s), v in mapping.items()}
        self.calls = []
        self.block_number = block_number

    def eth_call(self, to, data):
        key = (to.lower(), data[:10].lower())
        self.calls.append(key)
        if key not in self.m:
            raise KeyError(key)
        return self.m[key]


# ---------- decode string ----------
def test_decode_string_abi_dinamis():
    assert decode_string_result(dyn_str("WOJAK")) == "WOJAK"
    assert decode_string_result(dyn_str("TATA")) == "TATA"


def test_decode_string_bytes32_non_standar():
    assert decode_string_result(b32("TATA")) == "TATA"
    assert decode_string_result(b32("SWARM")) == "SWARM"


def test_decode_string_kosong_atau_sampah_hasil_none():
    for raw in ("0x", "", "0xzz", None, 123, "0x" + w(0)):
        assert decode_string_result(raw) is None


def test_decode_string_byte32_bukan_teks_hasil_none():
    assert decode_string_result("0x" + w(0)[:-2] + "05") is None    # 0x…0005 (non-teks)


def test_decode_string_utf8_rusak_hasil_none():
    raw = "0x" + w(32) + w(2) + "fffe".ljust(64, "0")
    assert decode_string_result(raw) is None


def test_decode_string_memangkas_nul_di_ekor():
    assert decode_string_result("0x" + w(32) + w(5) + "5441544100".ljust(64, "0")) == "TATA"


# ---------- decimals ----------
def test_fetch_decimals_valid():
    v = FakeView({(ADDR, DEC): "0x" + w(18)})
    assert fetch_decimals(v, ADDR) == 18


def test_fetch_decimals_nol_ditolak():
    v = FakeView({(ADDR, DEC): "0x" + w(0)})
    with pytest.raises(ValueError):
        fetch_decimals(v, ADDR)


def test_fetch_decimals_di_luar_rentang_ditolak():
    for d in (37, 255):
        v = FakeView({(ADDR, DEC): "0x" + w(d)})
        with pytest.raises(ValueError):
            fetch_decimals(v, ADDR)


def test_fetch_decimals_balasan_kosong_ditolak():
    v = FakeView({(ADDR, DEC): "0x"})
    with pytest.raises(ValueError) as ei:
        fetch_decimals(v, ADDR)
    assert "rusak" in str(ei.value) or "kosong" in str(ei.value)


def test_validate_decimals_dipakai_konsisten():
    v = FakeView({(ADDR, DEC): "0x" + w(6)})
    assert fetch_decimals(v, ADDR) == money.validate_decimals(6)


# ---------- symbol ----------
def test_fetch_symbol_bytes32_tidak_crash():
    v = FakeView({(ADDR, SYM): "0x" + w(0)[:-2] + "05"})
    assert fetch_symbol(v, ADDR) is None


def test_fetch_symbol_dinamis():
    v = FakeView({(ADDR, SYM): dyn_str("CHOP")})
    assert fetch_symbol(v, ADDR) == "CHOP"


def test_fetch_symbol_error_hop_tidak_melempar():
    def boom(to, data):
        raise RuntimeError("hop mati")
    v = type("V", (), {"eth_call": staticmethod(boom), "block_number": 1})()
    assert fetch_symbol(v, ADDR) is None


# ---------- cache ----------
def test_cache_put_get_roundtrip(tmp_path):
    p = tmp_path / "meta.json"
    c = TokenMetaCache(str(p), ttl_s=100, clock=lambda: 1000.0)
    m = TokenMeta(address=ADDR, decimals=18, symbol="WOJAK", source="onchain", ts=1000.0)
    c.put(m)
    assert p.exists()
    again = TokenMetaCache(str(p), ttl_s=100, clock=lambda: 1050.0).get(ADDR)
    assert again == m


def test_cache_kedaluwarsa_ttl(tmp_path):
    c = TokenMetaCache(str(tmp_path / "m.json"), ttl_s=100, clock=lambda: 1000.0)
    c.put(TokenMeta(address=ADDR, decimals=18, ts=1000.0))
    assert c.get(ADDR) is not None
    c.clock = lambda: 1101.0
    assert c.get(ADDR) is None


def test_cache_file_rusak_dianggap_kosong(tmp_path):
    p = tmp_path / "m.json"
    p.write_text("{bukan json", encoding="utf-8")
    c = TokenMetaCache(str(p), clock=lambda: 1.0)
    assert c.get(ADDR) is None
    assert c.entries() == {}


def test_cache_bentuk_file_json_stabil(tmp_path):
    p = tmp_path / "m.json"
    c = TokenMetaCache(str(p), clock=lambda: 5.0)
    c.put(TokenMeta(address=ADDR, decimals=6, symbol="USDG", source="onchain", ts=5.0))
    j = json.loads(p.read_text(encoding="utf-8"))
    assert j["version"] == 1 and ADDR.lower() in {k.lower() for k in j["tokens"]}


# ---------- fetch_token_meta ----------
def test_fetch_token_meta_pakai_cache_kedua_kali(tmp_path):
    v = FakeView({(ADDR, DEC): "0x" + w(18), (ADDR, SYM): dyn_str("WOJAK")})
    c = TokenMetaCache(str(tmp_path / "m.json"), ttl_s=3600, clock=lambda: 100.0)
    m1 = fetch_token_meta(v, ADDR, cache=c)
    n1 = len(v.calls)
    m2 = fetch_token_meta(v, ADDR, cache=c)
    assert (m1.decimals, m1.symbol) == (18, "WOJAK")
    assert m2 == m1 and len(v.calls) == n1            # tidak ada panggilan baru
    assert n1 == 2                                    # decimals + symbol


def test_fetch_token_meta_tanpa_cache_selalu_baca(tmp_path):
    v = FakeView({(ADDR, DEC): "0x" + w(18), (ADDR, SYM): dyn_str("WOJAK")})
    fetch_token_meta(v, ADDR)
    fetch_token_meta(v, ADDR)
    assert len(v.calls) == 4


def test_fetch_token_meta_decimals_rusak_ditolak(tmp_path):
    v = FakeView({(ADDR, DEC): "0x" + w(0), (ADDR, SYM): dyn_str("X")})
    with pytest.raises(ValueError):
        fetch_token_meta(v, ADDR)
