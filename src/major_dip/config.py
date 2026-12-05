"""Major Dip Reclaim config — FROZEN dataclass (dari backtest 31/08, docs/major_dip_reclaim_backtest.md)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MDConfig:
    network: str = "robinhood"
    # universe gate
    min_mcap_usd: float = 50_000_000.0
    min_liquidity_usd: float = 500_000.0
    # strategy (hasil backtest konservatif yang positif)
    pump_pct: float = 30.0          # naik >=30% dari baseline 20 bar
    baseline_bars: int = 20
    retrace_pct: float = 15.0       # turun >=15% dari peak
    absorb_bars: int = 3            # 3 bar no-new-low (4h bars)
    tp_pct: float = 15.0
    sl_pct: float = -15.0
    max_hold_bars: int = 42         # 42 bar 4h = 7 hari
    # execution
    capital_usd: float = 1_000.0
    fee_roundtrip: float = 0.006    # 0.3% x2 (dicatat, tidak mengubah TP/SL)
    interval_s: float = 4 * 3600.0  # poll per bar 4h
    geckoterminal_base: str = "https://api.geckoterminal.com/api/v2"
