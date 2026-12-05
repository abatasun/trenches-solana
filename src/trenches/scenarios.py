"""Skenario sintetis deterministik untuk sensitivity analysis.

Setiap skenario = satu cerita pasar yang khas. Semua fixture pure data —
tanpa look-ahead, tanpa I/O.
"""
from __future__ import annotations

from .machine import MarketSnapshot

_STEP = 300.0


def _series(pairs) -> list[MarketSnapshot]:
    """pairs = [(price, volume), ...]; liquidity default 50k."""
    ts = 1_700_000_000.0
    out = []
    for price, vol in pairs:
        out.append(MarketSnapshot(ts=ts, price_usd=price, volume_usd=vol, liquidity_usd=50_000))
        ts += _STEP
    return out


def s1_win_reclaim() -> list[MarketSnapshot]:
    """Setup sehat: pump -> retrace -> absorb -> reclaim -> entry 1/2/3 -> TP1/2/3 (exit)."""
    return _series([
        # pump
        (1.00, 8_000), (1.10, 9_000), (1.40, 30_000), (1.90, 35_000), (2.10, 40_000),
        # retrace -35%
        (1.85, 25_000), (1.60, 18_000), (1.42, 12_000), (1.36, 9_000),
        # absorb (8 bars no new low, volume kontrak)
        (1.38, 5_000), (1.37, 4_800), (1.39, 4_500), (1.38, 4_200), (1.40, 4_000),
        (1.41, 3_800), (1.39, 3_600), (1.40, 3_400),
        # reclaim (3 bars, volume REBOUND > 2x median absorb ~4.3k)
        (1.60, 10_000), (1.62, 10_500), (1.64, 11_000),
        # entry 1, retest -> entry 2, new high -> entry 3
        (2.15, 15_000), (2.10, 12_000), (2.18, 13_000), (2.60, 20_000),
        # TP runs
        (3.30, 25_000), (4.20, 30_000), (5.90, 35_000),
    ])


def s2_death_spiral() -> list[MarketSnapshot]:
    """Pump lalu dump terus: harus DEAD tanpa trade."""
    return _series([
        (1.00, 20_000), (1.20, 22_000), (1.60, 45_000), (2.00, 50_000),
        (1.80, 15_000), (1.50, 12_000), (1.20, 9_000), (0.90, 7_000), (0.60, 6_000), (0.40, 5_000),
    ])


def s3_sl_after_entry() -> list[MarketSnapshot]:
    """Reclaim -> entry -> harga crash -> SL (exit rugi)."""
    return _series([
        (1.00, 8_000), (1.10, 9_000), (1.40, 30_000), (1.90, 35_000), (2.10, 40_000),
        (1.85, 25_000), (1.60, 18_000), (1.42, 12_000), (1.36, 9_000),
        (1.38, 5_000), (1.37, 4_800), (1.39, 4_500), (1.38, 4_200), (1.40, 4_000),
        (1.41, 3_800), (1.39, 3_600), (1.40, 3_400),
        (1.60, 10_000), (1.62, 10_500), (1.64, 11_000),
        (2.15, 15_000),                      # ENTRY_1
        (2.10, 12_000), (2.18, 13_000),      # ENTRY_2
        (2.60, 20_000),                      # ENTRY_3 (avg ~2.31)
        (1.45, 15_000),                      # crash -> SL (-37%)
        (1.20, 10_000), (1.00, 8_000),
    ])


def s4_no_setup_sideways() -> list[MarketSnapshot]:
    """Sideways tanpa pump: tidak ada trade sama sekali."""
    return _series([
        (1.00, 8_000), (1.02, 7_500), (0.99, 8_200), (1.01, 7_800), (1.00, 8_000),
        (1.03, 7_200), (0.98, 8_500), (1.02, 7_600), (1.01, 7_900), (1.00, 8_000),
        (1.02, 7_400), (0.99, 8_300), (1.01, 7_700), (1.00, 8_100), (1.03, 7_300),
    ])


def s5_retest_then_tp1() -> list[MarketSnapshot]:
    """Entry 1 + 2 + 3 (new high cepat), lalu sideways di bawah TP1 -> posisi tetap buka."""
    return _series([
        (1.00, 8_000), (1.10, 9_000), (1.40, 30_000), (1.90, 35_000), (2.10, 40_000),
        (1.85, 25_000), (1.60, 18_000), (1.42, 12_000), (1.36, 9_000),
        (1.38, 5_000), (1.37, 4_800), (1.39, 4_500), (1.38, 4_200), (1.40, 4_000),
        (1.41, 3_800), (1.39, 3_600), (1.40, 3_400),
        (1.60, 10_000), (1.62, 10_500), (1.64, 11_000),
        (2.15, 15_000),                      # ENTRY_1
        (2.10, 12_000), (2.18, 13_000),      # ENTRY_2
        (3.10, 18_000),                      # ENTRY_3 (new high) -> avg ~2.48, TP1 butuh 3.47
        (3.00, 16_000), (3.05, 15_000), (2.95, 14_000), (3.00, 15_000),  # sideways, no TP
    ])


def s6_death_after_entry() -> list[MarketSnapshot]:
    """Entry berhasil, lalu bar berikutnya liquidity hilang: SELL_FULL (exit darurat)."""
    base = _series([
        (1.00, 8_000), (1.10, 9_000), (1.40, 30_000), (1.90, 35_000), (2.10, 40_000),
        (1.85, 25_000), (1.60, 18_000), (1.42, 12_000), (1.36, 9_000),
        (1.38, 5_000), (1.37, 4_800), (1.39, 4_500), (1.38, 4_200), (1.40, 4_000),
        (1.41, 3_800), (1.39, 3_600), (1.40, 3_400),
        (1.60, 10_000), (1.62, 10_500), (1.64, 11_000),
        (2.15, 15_000),                      # ENTRY_1 (liq normal 50k)
        (2.30, 20_000),                      # naik dulu...
        (2.20, 12_000),                      # ...lalu bar ini liquidity mati -> SELL_FULL
    ])
    # bar terakhir: liquidity dries
    last = base[-1]
    base[-1] = MarketSnapshot(last.ts, price_usd=last.price_usd,
                              volume_usd=last.volume_usd, liquidity_usd=2_000)
    return base


def s7_chop_tp_zone() -> list[MarketSnapshot]:
    """Position buka, harga chop bolak-balik di zona TP1 -> TP1 harus fire SEKALI (loop guard)."""
    series = [
        (1.00, 8_000), (1.10, 9_000), (1.40, 30_000), (1.90, 35_000), (2.10, 40_000),
        (1.85, 25_000), (1.60, 18_000), (1.42, 12_000), (1.36, 9_000),
        (1.38, 5_000), (1.37, 4_800), (1.39, 4_500), (1.38, 4_200), (1.40, 4_000),
        (1.41, 3_800), (1.39, 3_600), (1.40, 3_400),
        (1.60, 10_000), (1.62, 10_500), (1.64, 11_000),
        (2.15, 15_000), (2.10, 12_000), (2.18, 13_000), (2.60, 20_000),   # ENTRY 1/2/3, avg ~2.31
    ]
    # chop di zona TP1 (3.23): naik-turun melewati threshold berkali-kali
    chop = []
    for i in range(60):
        p = 3.30 if i % 2 == 0 else 3.10
        chop.append((p, 12_000 + (i % 3) * 1_000))
    return _series(series + chop)


def s8_chop_sl_zone() -> list[MarketSnapshot]:
    """Position buka, harga chop di zona SL -> SL harus fire SEKALI (loop guard)."""
    series = [
        (1.00, 8_000), (1.10, 9_000), (1.40, 30_000), (1.90, 35_000), (2.10, 40_000),
        (1.85, 25_000), (1.60, 18_000), (1.42, 12_000), (1.36, 9_000),
        (1.38, 5_000), (1.37, 4_800), (1.39, 4_500), (1.38, 4_200), (1.40, 4_000),
        (1.41, 3_800), (1.39, 3_600), (1.40, 3_400),
        (1.60, 10_000), (1.62, 10_500), (1.64, 11_000),
        (2.15, 15_000), (2.10, 12_000), (2.18, 13_000), (2.60, 20_000),   # ENTRY 1/2/3, avg ~2.31
    ]
    # chop di zona SL (1.50): turun-naik melewati threshold berkali-kali
    chop = []
    for i in range(60):
        p = 1.45 if i % 2 == 0 else 1.60
        chop.append((p, 12_000 + (i % 3) * 1_000))
    return _series(series + chop)


def s9_tp2_then_crash() -> list[MarketSnapshot]:
    """TP1 + TP2 jalan, lalu crash -> sisa posisi di-SL (partial TP + SL coexist)."""
    return _series([
        (1.00, 8_000), (1.10, 9_000), (1.40, 30_000), (1.90, 35_000), (2.10, 40_000),
        (1.85, 25_000), (1.60, 18_000), (1.42, 12_000), (1.36, 9_000),
        (1.38, 5_000), (1.37, 4_800), (1.39, 4_500), (1.38, 4_200), (1.40, 4_000),
        (1.41, 3_800), (1.39, 3_600), (1.40, 3_400),
        (1.60, 10_000), (1.62, 10_500), (1.64, 11_000),
        (2.15, 15_000), (2.10, 12_000), (2.18, 13_000), (2.60, 20_000),   # ENTRY 1/2/3, avg ~2.31
        (3.30, 25_000),   # +42.8% -> TP1
        (4.20, 30_000),   # +81.8% -> TP2
        (1.30, 15_000),   # crash -> SL sisa posisi
        (1.10, 10_000),
    ])


def s10_distribution_after_pump() -> list[MarketSnapshot]:
    """Type-2 dip (playbook): pump -> retrace -> no-new-low TAPI volume tetap tinggi
    (repeated rejection / distribusi) -> harus DISTRIBUTING, TIDAK entry."""
    return _series([
        # pump
        (1.00, 8_000), (1.10, 9_000), (1.40, 30_000), (1.90, 35_000), (2.10, 40_000),
        # retrace -35% (volume masih tinggi)
        (1.85, 32_000), (1.60, 28_000), (1.42, 25_000), (1.36, 22_000),
        # no-new-low TAPI volume TETAP TINGGI (tidak kontraksi) -> distribution
        # 8 bar (absorb_bars) + 3 bar (dist_reject_bars) = 11 bar total
        (1.38, 26_000), (1.37, 25_000), (1.39, 24_000), (1.38, 23_000),
        (1.40, 22_000), (1.41, 22_000), (1.39, 22_000), (1.40, 22_000),
        (1.38, 21_000), (1.39, 21_000), (1.40, 21_000),
    ])


SCENARIOS: dict[str, list[MarketSnapshot]] = {
    "s1_win_reclaim": s1_win_reclaim(),
    "s2_death_spiral": s2_death_spiral(),
    "s3_sl_after_entry": s3_sl_after_entry(),
    "s4_no_setup": s4_no_setup_sideways(),
    "s5_retest_tp1": s5_retest_then_tp1(),
    "s6_death_after_entry": s6_death_after_entry(),
    "s7_chop_tp_zone": s7_chop_tp_zone(),
    "s8_chop_sl_zone": s8_chop_sl_zone(),
    "s9_tp2_then_crash": s9_tp2_then_crash(),
    "s10_distribution": s10_distribution_after_pump(),
}
