"""LP Yield math — fee accrual + IL mark-to-market (pure functions, testable).

Model LP paper:
- Deposit $X di price P0: setara token (X/2 / P0 NET + X/2 USDG).
- Nilai posisi LP di price P (dgn share tetap, range aktif):
    V_lp(P) = 2 * sqrt(X/2 * X/2) ... pendekatan CLMM aktif yang fair di range:
    Untuk range yang menahan harga, nilai posisi LP ≈ X * sqrt(P0/P) * ...
  Kita pakai model klasik UniV2-style sebagai aproksimasi konservatif:
    V_lp(P) = k1 * sqrt(P) + k2 / sqrt(P), dengan k1 = X/2 / sqrt(P0), k2 = X/2 * sqrt(P0)
  (Pada P = P0, V_lp = X. Simetris, dan IL formula standar berlaku.)
- Fee: share = X / (pool_liquidity + X) dari fee pool period * fee_capture_rate.
- Rebalance: bila |P/P0 - 1| > rebalance_range_pct → reset entry ke P,
  biaya rebalance_cost_pct dari posisi.
"""
from __future__ import annotations

import math


def position_value(position_usdc: float, entry_price: float, current_price: float) -> float:
    """Nilai posisi LP di current_price (model UniV2: x*y=k → V = X * sqrt(P/P0)).

    Pada P = P0 → V = X. Simetris, IL standar berlaku (LP selalu <= HODL).
    Aproksimasi konservatif utk CLMM range-aktif: fee capture terpisah di fee_share.
    """
    if entry_price <= 0 or position_usdc <= 0 or current_price <= 0:
        return position_usdc
    return position_usdc * math.sqrt(current_price / entry_price)


def hodl_value(position_usdc: float, entry_price: float, current_price: float) -> float:
    """Nilai kalau modal yg sama di-HODL 50:50 saat entry (USDG stabil, NET naik/turun penuh)."""
    if entry_price <= 0 or current_price <= 0:
        return position_usdc
    usdc_part = position_usdc / 2
    net_part = (position_usdc / 2) / entry_price
    return usdc_part + net_part * current_price


def impermanent_loss(position_usdc: float, entry_price: float, current_price: float) -> float:
    """IL dalam USD: (V_hodl - V_lp). Positif = LP kalah vs HODL."""
    return hodl_value(position_usdc, entry_price, current_price) - position_value(
        position_usdc, entry_price, current_price)


def fee_share(capital_usdc: float, pool_liquidity_usd: float, pool_volume_usd: float,
              fee_tier: float, capture_rate: float, hours: float) -> float:
    """Fee yang ditangkap posisi kita selama `hours` jam.

    share = capital / (pool_liq + capital) — proporsional TVL.
    fee pool = volume * fee_tier. Kita ambil capture_rate dari itu.
    """
    if pool_liquidity_usd <= 0 or capital_usdc <= 0 or hours <= 0:
        return 0.0
    share = capital_usdc / (pool_liquidity_usd + capital_usdc)
    pool_fee = pool_volume_usd * fee_tier * (hours / 24.0)
    return pool_fee * capture_rate * share


def needs_rebalance(entry_price: float, current_price: float, range_pct: float) -> bool:
    """True kalau harga keluar range ±range_pct dari entry."""
    if entry_price <= 0:
        return False
    return abs(current_price / entry_price - 1.0) * 100 > range_pct


def rebalance_cost(position_usdc: float, cost_pct: float) -> float:
    """Biaya rebalance (swap fee + slippage) dalam USD."""
    return position_usdc * cost_pct / 100.0
