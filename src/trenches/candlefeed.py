"""Candle feed — ubah data OHLCV historis menjadi stream MarketSnapshot.

⚠️ KETERBATASAN JUJUR:
- OHLCV tidak membawa liquidity per bar. Endpoint GeckoTerminal hanya
  memberi liquidity saat ini (snapshot). Untuk backtest historis:
  - `liquidity_usd` diisi nilai snapshot terkini (approksimasi konstan)
  - ATAU nonaktifkan gate liquidity (min_liquidity=0) supaya tidak ada
    look-ahead dari nilai liquidity hari ini.
- Volume per bar = volume USDT dari candle (bukan volume SOL).
- Machine butuh harga kontinu; candle 1h -> 1 snapshot per jam.
"""
from __future__ import annotations

import csv
from pathlib import Path

from .machine import MarketSnapshot


def load_ohlcv_csv(path: str | Path) -> list[MarketSnapshot]:
    """CSV format collect.py: ts,open,high,low,close,volume_usd -> snapshots.

    Satu snapshot per candle: price=close, volume=volume_usd.
    liquidity default 0 — caller harus set (atau nonaktifkan gate).
    """
    out: list[MarketSnapshot] = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            out.append(MarketSnapshot(
                ts=float(row["ts"]),
                price_usd=float(row["close"]),
                volume_usd=float(row["volume_usd"]),
                liquidity_usd=0.0,  # tidak tersedia historis — lihat warning di atas
            ))
    return out


def attach_snapshot_liquidity(snapshots: list[MarketSnapshot], liquidity_now: float) -> list[MarketSnapshot]:
    """Isi liquidity dengan nilai snapshot terkini (approksimasi konstan).

    Ini BUKAN look-ahead jika dipakai sebagai "asumsi liquidity tetap" —
    tapi harus didisklosur. Alternatif lebih ketat: biarkan 0 dan set
    min_liquidity_usd=0 di config backtest.
    """
    return [MarketSnapshot(s.ts, s.price_usd, s.volume_usd, liquidity_now,
                           s.holders, s.top10_concentration) for s in snapshots]
