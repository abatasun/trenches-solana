# -*- coding: utf-8 -*-
"""C2 — keputusan harga dua lapis: HARD (ETH-terms / konsistensi internal) vs
ADVISORY (priceUsd DexScreener).

Bukti live 10/10: priceUsd DS tertinggal ~2,8-3,8% saat pool bergerak cepat,
sementara pemeriksaan ETH-terms (harga on-chain dalam ETH vs priceNative DS)
menyimpang hanya 0,00-0,07%. Jadi priceUsd TIDAK boleh jadi gerbang keras.
"""
from regime.onchain_price import price_verdict


def test_semua_sehat():
    v = price_verdict(px_usd="0.0012", dev_hard_pct="0.05", dev_usd_pct="0.4")
    assert v["ok"] is True and v["warn"] is None and v["reasons"] == []


def test_dev_hard_besar_ditolak():
    v = price_verdict(px_usd="0.0012", dev_hard_pct="3.2", dev_usd_pct="0.1")
    assert v["ok"] is False and "ETH-terms" in v["reasons"][0]


def test_dev_usd_besar_hanya_peringatan():
    v = price_verdict(px_usd="0.0012", dev_hard_pct="0.02", dev_usd_pct="3.8")
    assert v["ok"] is True and v["warn"] and "priceUsd" in v["warn"]


def test_harga_kosong_ditolak():
    assert price_verdict(px_usd=None, dev_hard_pct="0.01")["ok"] is False


def test_tick_tak_sepakat_ditolak():
    assert price_verdict(px_usd="1", dev_hard_pct="0.01", tick_ok=False)["ok"] is False


def test_base_quote_tak_sepakat_ditolak():
    assert price_verdict(px_usd="1", dev_hard_pct="0.01", agree=False)["ok"] is False


def test_tanpa_pemeriksaan_hard_ditolak():
    v = price_verdict(px_usd="1", dev_hard_pct=None, dev_usd_pct="0.01")
    assert v["ok"] is False and "pemeriksaan" in v["reasons"][0]
