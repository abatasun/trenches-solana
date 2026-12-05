# -*- coding: utf-8 -*-
"""Tes K103: cross-rate quote 'other' — usdg_per_quote + wiring reader.

Semua jaringan di-mock: DS fetch via ds_fetch injection, slot0 via view fake.
"""
import sys
from decimal import Decimal
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from regime import crossrate as cr  # noqa: E402

USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
LLY = "0x8005d266423c7ea827372c9c864491e5786600ea"


def ds_pairs(addr, pair, liq=100000.0):
    """Fake DS payload: satu pair (addr↔USDG)."""
    return {"pairs": [{"chainId": "robinhood", "dexId": "uniswap",
                       "baseToken": {"address": addr},
                       "quoteToken": {"address": USDG},
                       "liquidity": {"usd": liq},
                       "pairAddress": pair}]}



def addr_pair(byte):
    """Alamat pair 20-byte valid (40 hex chars) utk fixture DS."""
    return "0x" + ("%02x" % byte) * 20

class FakeView:
    block_number = 99


def test_usdg_per_quote_usdg_c0_inverse():
    """USDG = currency0 (alamat lebih kecil) → raw01=quote-per-USDG → invers."""
    c = cr.CrossRate(USDG, ds_fetch=lambda a: ds_pairs(LLY, "0x" + "aa" * 20))
    pair = "0x" + "aa" * 20

    def fake_dec(view, a):
        return 6 if a == USDG else 18
    # USDG < LLY by address → c0_is_usdg True → raw01 = LLY-per-USDG (raw)
    # LLY ~1274 USDG → LLY-per-USDG ~ 1/1274
    raw01 = Decimal(1) / Decimal(1274)
    # USDG(c0,dec6) ↔ LLY(c1,dec18): raw01 dgn faktor dec → USDG-dalam-LLY.
    # Fixture raw01=1/1274 (USDG per LLY) → setelah faktor 1e-12 jadi 7.85e-16
    # USDG-dalam-LLY → invers = 1.27e15. Fixture harus pakai raw01=1/1274*1e12
    # agar hasil = 1274 (bukti live: raw 7.8475e8 × 1e-12 = 7.85e-4 → invers 1274).
    raw01 = Decimal(1) / Decimal(1274) * (Decimal(10) ** 12)
    out = c.usdg_per_quote(LLY, FakeView(), read_slot0=lambda v, p, k: (0, 0, None),
                           raw01_of=lambda s: raw01,
                           fetch_decimals=fake_dec,
                           pool_tokens=lambda v, p, k: (USDG, LLY))
    assert float(out) == pytest.approx(1274.0, rel=1e-9)


def test_usdg_per_quote_usdg_c1_direct():
    """quote = currency0 (alamat USDG lebih besar — kasus hipotetis) → arah langsung."""
    fake_quote = "0x" + "01" * 20           # lebih kecil dari USDG
    c = cr.CrossRate(USDG, ds_fetch=lambda a: ds_pairs(fake_quote, "0x" + "bb" * 20))

    def fake_dec(view, a):
        return 18
    raw01 = Decimal("2.5")
    out = c.usdg_per_quote(fake_quote, FakeView(), read_slot0=lambda v, p, k: (0, 0, None),
                           raw01_of=lambda s: raw01,
                           fetch_decimals=fake_dec,
                           pool_tokens=lambda v, p, k: (fake_quote, USDG))
    assert out == Decimal("2.5")


def test_meta_ttl_cache():
    """DS fetch hanya 1x dalam TTL meski lookup 3x."""
    calls = []

    def ds(a):
        calls.append(a)
        return ds_pairs(LLY, addr_pair(0xcc))

    c = cr.CrossRate(USDG, ds_fetch=ds)
    for _ in range(3):
        c.usdg_per_quote(LLY, FakeView(), read_slot0=lambda v, p, k: (0, 0, None),
                         raw01_of=lambda s: Decimal(1))
    assert len(calls) == 1
    assert c.stats["hit"] == 2 and c.stats["miss"] == 1


def test_ds_gagal_fail_open():
    """DS error → None, tidak melempar."""
    def boom(a):
        raise IOError("ds down")
    c = cr.CrossRate(USDG, ds_fetch=boom)
    out = c.usdg_per_quote(LLY, FakeView(), read_slot0=lambda v, p, k: (0, 0, None),
                           raw01_of=lambda s: Decimal(1))
    assert out is None and c.stats["fail"] == 1


def test_slot0_gagal_fail_open():
    """Slot0 pool cross revert → None."""
    c = cr.CrossRate(USDG, ds_fetch=lambda a: ds_pairs(LLY, addr_pair(0xdd)))

    def boom(v, p, k):
        raise RuntimeError("revert")
    out = c.usdg_per_quote(LLY, FakeView(), read_slot0=boom,
                           raw01_of=lambda s: Decimal(1))
    assert out is None


def test_pair_tak_ketemu_fail_open():
    """DS sukses tapi tak ada pair USDG → None."""
    c = cr.CrossRate(USDG, ds_fetch=lambda a: {"pairs": []})
    out = c.usdg_per_quote(LLY, FakeView(), read_slot0=lambda v, p, k: (0, 0, None),
                           raw01_of=lambda s: Decimal(1))
    assert out is None
