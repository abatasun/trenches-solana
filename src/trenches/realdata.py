"""Demo series — gabungan data REAL (tertangkap dari API) + sintetis BERLABEL.

INTEGRITY:
- Baris 1-3: data OHLCV REAL dari GeckoTerminal (CYBERLEEK/SOL pool,
  diambil 2026-08-25 sebelum rate limit). [REAL]
- Baris 4+: SINTETIS — dibuat mengikuti skala harga/volume real, untuk demo
  pipeline backtest-csv. BUKAN data asli. Jangan dipakai sebagai bukti edge.
"""
from __future__ import annotations

from .machine import MarketSnapshot

# [ts, close, volume_usd] — REAL dari respons OHLCV 1h
_REAL = [
    (1787659200, 0.017177694294460116, 370845.81),
    (1787662800, 0.020495839304768542, 745565.63),
    (1787666400, 0.020735161111076934, 1407556.11),
]

# baris SINTETIS lanjutan (berlabel!) — membentuk penurunan bertahap
# supaya machine punya konteks sebelum pump-reclaim demo
_SYNTH = [
    (1787630400, 0.01520, 310000),
    (1787626800, 0.01400, 190000),
    (1787623200, 0.01350, 210000),
    (1787619600, 0.01420, 270000),
    (1787616000, 0.01380, 310000),
    (1787612400, 0.01250, 180000),
    (1787608800, 0.01300, 240000),
    (1787605200, 0.01280, 290000),
    (1787601600, 0.01190, 210000),
    (1787598000, 0.01200, 260000),
    (1787594400, 0.01150, 310000),
    (1787590800, 0.01080, 190000),
    (1787587200, 0.01100, 230000),
    (1787583600, 0.01050, 280000),
    (1787580000, 0.00980, 250000),
    (1787576400, 0.01020, 270000),
    (1787572800, 0.00950, 210000),
    (1787569200, 0.00980, 300000),
]


def demo_cyberleek() -> list[MarketSnapshot]:
    """Demo: 3 bar REAL + 18 bar SINTETIS (berlabel), liquidity snapshot real $1.7M."""
    rows = _SYNTH + _REAL  # ascending by ts
    rows.sort(key=lambda r: r[0])
    return [MarketSnapshot(ts=float(r[0]), price_usd=float(r[1]),
                           volume_usd=float(r[2]), liquidity_usd=1_729_072)
            for r in rows]
