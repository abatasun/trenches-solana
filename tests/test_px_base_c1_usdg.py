# -*- coding: utf-8 -*-
"""Repro bug dev USD-terms 1e24 (usdg, v4, base=currency1).

Akar: px_base_in_quote/price_from_tick menerima dec0/dec1 (urutan CURRENCY:
currency0, currency1), tapi price_from_pool/tick_crosscheck memasukannya
dec_base/dec_quote (urutan BASE/QUOTE). Benar hanya saat base_is_c0=True;
saat base=currency1 (alamat > USDG) tanda eksponen kebalik -> galat
10^(2*(dec_gap)) = 1e24 utk pasangan 18/6.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from decimal import Decimal
from regime import money
from regime.onchain_price import price_from_pool, tick_crosscheck

TOL = Decimal("1e-18")


def _sqrt_for_p_raw(p_raw):
    """sqrtPriceX96 dari p_raw = amount1_raw/amount0_raw."""
    return int(Decimal(p_raw).sqrt() * money._Q96)


def _tick_for_h01(h01):
    """Tick integer terdekat dgn 1.0001^t = h01."""
    return int(round(Decimal(str(h01)).ln() / Decimal("1.0001").ln()))


def test_usdg_base_is_c1_px_q_tetap_harga_base_per_quote():
    """Jalur sqrt & jalur tick tetap sepakat utk KEDUA orientasi.

    (Sebelum fix keduanya self-consisten tapi sama-sama salah orientasi.)
    """
    # base=c0: p_raw 5e-13 -> h01 = 5e-13*10^(18-6) = 0.5 (base dalam USDG)
    sqrt_c0 = _sqrt_for_p_raw(Decimal("5e-13"))
    tick_c0 = _tick_for_h01(Decimal("0.5") * (Decimal(10) ** -12))
    tc = tick_crosscheck(sqrt_c0, tick_c0, 18, 6, base_is_c0=True)
    assert abs(tc["px_sqrt"] - Decimal("0.5")) < TOL
    # jalur tick diskrit (FLOOR 1 tick = 0,01%) -> toleransi relatif 1e-4
    assert abs(tc["px_tick"] - Decimal("0.5")) < Decimal("0.5e-4")

    # base=c1: p_raw 2e12 -> h01 = 2e12*10^(6-18) = 2.0 USDG per base -> px=0.5
    sqrt_c1 = _sqrt_for_p_raw(Decimal("2e12"))
    tick_c1 = _tick_for_h01(Decimal("2.0") * (Decimal(10) ** 12))
    tc2 = tick_crosscheck(sqrt_c1, tick_c1, 18, 6, base_is_c0=False)
    # BUG lama: px_sqrt = 1/(2e12*10^(18-6)) = 5e-25 -> dev 1e24 vs acuan 0.5
    assert abs(tc2["px_sqrt"] - Decimal("0.5")) < TOL, (
        f"px_sqrt salah orientasi saat base=currency1: {tc2['px_sqrt']}")
    assert abs(tc2["px_tick"] - Decimal("0.5")) < Decimal("0.5e-4")


def test_usdg_v4_base_c1_usd_terms_tanpa_galat_pangkat():
    """Pool base(18dec)/USDG(6dec), base=currency1, harga $0.5/base.

    Sebelum fix: dev vs acuan API $0.5 = +1e24 (persis pola log produksi).
    """
    sqrt = _sqrt_for_p_raw(Decimal("2e12"))
    tick = _tick_for_h01(Decimal("2.0") * (Decimal(10) ** 12))
    d = price_from_pool(sqrt, tick, dec_base=18, dec_quote=6,
                        base_is_c0=False, anchor_eth_usd=None, quote_kind="usdg")
    assert abs(d["px_base_in_quote"] - Decimal("0.5")) < TOL, d["px_base_in_quote"]
    assert abs(d["px_usd"] - Decimal("0.5")) < TOL, f"px_usd salah: {d['px_usd']}"
    assert d["tick_ok"] is True
    dev = money.dev_pct(Decimal("0.5"), d["px_usd"])
    assert dev is not None and abs(dev) < Decimal("0.01"), f"dev {dev}%"


def test_usdg_v4_base_c0_tetap_benar_regresi():
    """Orientasi base=currency0 tidak boleh berubah oleh fix."""
    sqrt = _sqrt_for_p_raw(Decimal("5e-13"))
    tick = _tick_for_h01(Decimal("0.5") * (Decimal(10) ** -12))
    d = price_from_pool(sqrt, tick, dec_base=18, dec_quote=6,
                        base_is_c0=True, anchor_eth_usd=None, quote_kind="usdg")
    assert abs(d["px_base_in_quote"] - Decimal("0.5")) < TOL
    assert abs(d["px_usd"] - Decimal("0.5")) < TOL
    assert d["tick_ok"] is True


def test_reproduksi_angka_produksi_0xc0d645():
    """Reproduksi persis row log: tick 212058, dec 18/6, px_api 617.86.

    Pool nyata 0xc0d645: base=currency1, px_onchain tercatat 6.178658e-22
    (galat 1e24). Setelah fix, px_usd wajib dekat px_api.
    """
    tick = 212058
    # base=currency1: h01 (c0=USDG dalam c1=base) = 1.0001^tick * 10^(6-18)
    h01_benar = (Decimal("1.0001") ** tick) * (Decimal(10) ** (6 - 18))
    px_api = Decimal("617.86")
    # px_onchain lama = 1/(1.0001^tick * 10^(18-6)) == 6.178658e-22 (bukti akar masalah)
    px_onchain_lama = Decimal(1) / ((Decimal("1.0001") ** tick)
                                    * (Decimal(10) ** (18 - 6)))
    assert abs(px_onchain_lama / Decimal("6.178658e-22") - 1) < Decimal("0.01")
    # px benar = 1/h01 harus dekat px_api (harga pasar real saat itu)
    px_benar = Decimal(1) / h01_benar
    dev = money.dev_pct(px_api, px_benar)
    assert dev is not None and abs(dev) < Decimal("1"), (
        f"px_benar {px_benar} vs px_api {px_api}: dev {dev}%")
