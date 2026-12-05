"""LP Yield Bot config — FROZEN dataclass, pola sama dgn trenches config."""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass


@dataclass(frozen=True)
class LPConfig:
    # Network & pool target
    network: str = "robinhood"
    pool_address: str = "0x04263541986025755033c507d2c02863354abe64236878f3455b7d72ad9cce27"  # NET/USDG 1.5%
    pool_label: str = "NET/USDG 1.5%"
    fee_tier: float = 0.015  # 1.5%

    # Paper capital & alokasi
    capital_usd: float = 6_000.0

    # Asumsi fee capture (konservatif — CLMM aktif, LP lain profesional)
    fee_capture_rate: float = 0.30

    # Rebalance: kalau harga keluar dari range ±this% dari harga entry, rebalance
    # (simulasi: withdraw + deposit ulang di harga baru, tanggung swap cost)
    rebalance_range_pct: float = 20.0
    rebalance_cost_pct: float = 0.30  # estimasi swap fee+slippage per rebalance

    # Kill criteria (tournament rules: vs HODL, bounded)
    kill_days: int = 30
    kill_max_drawdown_pct: float = 20.0

    # K35 auto-migrate (inspirasi Krystal rebalance): pool kompetitor unggul
    # >= migrate_advantage_pct selama migrate_confirm_scans scan berurutan →
    # pindah posisi (bayar migrate_cost_pct dari posisi).
    migrate_advantage_pct: float = 50.0
    migrate_confirm_scans: int = 3
    migrate_cost_pct: float = 0.60

    # K36: copy-farming bid-bias mode (inspirasi unicrit-copy-farming):
    # single-sided USDG bid range → fee beli lebih tebal saat dump
    # (multiplier) TAPI IL lebih berat saat turun (multiplier IL).
    bid_bias_mode: bool = False
    bid_bias_fee_mult: float = 1.5
    bid_bias_il_mult: float = 1.25

    # Poll
    interval_s: float = 6 * 3600.0

    # API
    geckoterminal_base: str = "https://api.geckoterminal.com/api/v2"

    @classmethod
    def from_settings(cls, **overrides) -> "LPConfig":
        defaults = {f.name: f.default for f in dataclasses.fields(cls)}
        defaults.update(overrides)
        return cls(**defaults)
