# -*- coding: utf-8 -*-
"""C2 (10/10) — resolusi base/quote pool: v3 dari rantai (otoritatif), v4 dari urutan alamat.

Alasan: poolId v4 (bytes32) TIDAK bisa diurai balik jadi pasangan currency, jadi
untuk v4 urutan WAJIB mengikuti aturan Uniswap (currency0 < currency1) + hint quote.
Untuk v3 kita punya otoritas on-chain: `token0()`/`token1()`.
"""
import pytest

from regime import abi
from regime.onchain_price import ZERO, pool_tokens, resolve_base_quote

T0 = "0x" + "11" * 20          # alamat kecil
T1 = "0x" + "99" * 20          # alamat besar
BASE = T0
SEL0 = abi.selector("token0()")
SEL1 = abi.selector("token1()")
POOLV3 = "0x" + "ab" * 20


class FakeView:
    def __init__(self, m, block_number=1):
        self.m = {(k[0].lower(), k[1].lower()): v for k, v in m.items()}
        self.calls = []
        self.block_number = block_number

    def eth_call(self, to, data):
        self.calls.append((to.lower(), data[:10].lower()))
        return self.m.get((to.lower(), data[:10].lower()), "0x")


def w_addr(a):
    return "0x" + a[2:].rjust(64, "0")


def test_pool_tokens_v3_baca_token0_token1():
    v = FakeView({(POOLV3, SEL0): w_addr(T0), (POOLV3, SEL1): w_addr(T1)})
    assert pool_tokens(v, POOLV3, "v3") == (T0, T1)
    assert [c[1] for c in v.calls] == [SEL0, SEL1]


def test_pool_tokens_v4_butuh_pasangan_dari_luar():
    # poolId v4 tidak bisa diurai -> None (pemanggil wajib menyuplai pasangan)
    v = FakeView({})
    assert pool_tokens(v, "0x" + "cd" * 32, "v4") is None


def test_resolve_base_quote_v3_base_adalah_token0():
    q, is_c0 = resolve_base_quote("v3", T0, None, onchain_tokens=(T0, T1))
    assert (q, is_c0) == (T1, True)


def test_resolve_base_quote_v3_base_adalah_token1_dibalik():
    q, is_c0 = resolve_base_quote("v3", T1, None, onchain_tokens=(T0, T1))
    assert (q, is_c0) == (T0, False)


def test_resolve_base_quote_v3_token_tidak_ada_di_pool_fail_closed():
    with pytest.raises(ValueError):
        resolve_base_quote("v3", "0x" + "77" * 20, None, onchain_tokens=(T0, T1))


def test_resolve_base_quote_v3_tanpa_token_onchain_fail_closed():
    with pytest.raises(ValueError):
        resolve_base_quote("v3", T0, None, onchain_tokens=None)


def test_resolve_base_quote_v4_urutan_alamat():
    # BASE < WETH -> base = currency0
    assert resolve_base_quote("v4", BASE, T1) == (T1, True)
    # BASE > T0 -> base = currency1 (dibalik)
    assert resolve_base_quote("v4", T1, T0) == (T0, False)


def test_resolve_base_quote_v4_tanpa_hint_pakai_native_eth():
    q, is_c0 = resolve_base_quote("v4", T1, None)
    assert q == ZERO and is_c0 is False        # alamat 0x0 selalu terkecil


def test_resolve_base_quote_v4_hint_bukan_alamat_fail_closed():
    with pytest.raises(ValueError):
        resolve_base_quote("v4", T0, "bukan-alamat")
