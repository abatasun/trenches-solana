"""Trenches Playbook Bot — config.

Semua threshold dari playbook sebagai dataclass. Parameter FROZEN untuk
paper trade; hanya berubah lewat constructor / CLI flag, bukan edit file
di tengah jalan.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field


@dataclass(frozen=True)
class TrenchesConfig:
    # --- Network (geckoterminal network id: solana / robinhood / base / dll) ---
    network: str = "solana"
    # --- Discovery / proof-of-demand gate (dipakai di state WATCHING) ---
    min_liquidity_usd: float = 5_000.0       # pool reserves minimum
    min_volume_usd: float = 2_000.0          # rolling volume minimum utk qualify
    max_token_age_s: float = 24 * 3600.0     # gak kejar token terlalu tua (lifecycle pendek)
    min_holders: int = 50                    # dari Birdeye (None = lewati gate holders)

    # --- Pump detection (WATCHING -> PUMPED) ---
    pump_pct: float = 100.0                  # naik >= 100% dari baseline = pump
    pump_volume_mult: float = 2.0            # volume >= 2x rata-rata saat pump

    # --- Retrace (PUMPED -> RETRACING) ---
    retrace_pct: float = 30.0                # turun >= 30% dari peak

    # --- Absorption (RETRACING -> ABSORBED) ---
    absorb_bars: int = 8                     # N poll tanpa new low
    max_drawdown_pct: float = 70.0           # kalau udah -70% dari peak = bukan dip sehat
    volume_contract_mult: float = 0.6        # volume absorb <= 60% volume saat pump

    # --- Distribution (Type 2 dip) — playbook: volume tinggi + repeated rejection = AVOID ---
    # Harga berhenti bikin new low TAPI volume TIDAK kontraksi = distribution,
    # bukan healthy pullback. Setelah N bar volume tinggi -> DEAD (skip entry).
    dist_reject_bars: int = 3                # N bar no-new-low dgn volume tinggi -> distribution

    # --- Reclaim (ABSORBED -> RECLAIMED) — playbook: reclaim harus rebound volume + di atas baseline ---
    reclaim_confirm_bars: int = 3            # perlu 3 poll berturut di atas level
    reclaim_volume_mult: float = 2.0         # volume reclaim >= 2x median volume retrace (rebound kuat)
    reclaim_buffer_pct: float = 1.0          # reclaim harus > baseline + 1% (bukan sekadar sentuh)

    # --- Entry tranches (3 tahap, bukan all-in) ---
    alloc_frac: tuple[float, float, float] = (0.40, 0.30, 0.30)
    retest_range_pct: float = 5.0            # ENTRY_2: pullback ke reclaim level +/- 5%
    entry3_new_high: bool = True             # ENTRY_3: butuh new high di atas peak pump

    # --- Risk filter checklist (playbook bab 15) sebelum ENTRY_1 ---
    # Item yang bisa diverifikasi dari OHLCV + liquidity (tanpa wallet data).
    # Entry ditolak jika skor < min_checklist_score.
    min_checklist_score: int = 2             # dari maks 4 item — playbook: "kalau 2-3 lolos, jangan paksa"

    # --- Wallet layer (playbook bab 9-10 + @bandosei wallet tracking) ---
    # Hanya aktif kalau data tersedia (Birdeye API key). Kalau data None
    # (belum ada key) -> gate di-lewati, TIDAK memblokir entry.
    # min_holders (di atas) dipakai ulang di checklist wallet.
    max_top10_concentration_pct: float = 50.0  # top-10 wallet hold < 50% supply = ok
    max_holder_drop_pct: float = 25.0        # holders turun > 25% dari peak saat retrace = distribusi (block)

    # --- GMGN security hard-stop (docs: discard token kalau trigger) ---
    # Data disuplai dari luar (scan/gmgn.py) sbg field di MarketSnapshot —
    # machine tetap pure. Kalau field None -> gate di-lewati.
    gmgn_max_rug_ratio: float = 0.3          # rug_ratio > 0.3 = discard
    gmgn_max_sell_tax: float = 0.10          # sell_tax > 0.10 = discard
    gmgn_max_top10_rate: float = 0.6         # top_10_holder_rate > 0.6 = discard
    gmgn_min_smart_degens: int = 0           # smart_degen_count; 0 = nonaktif (jangan wajibkan)
    gmgn_max_bundler_rate: float = 1.0       # bundler_rate; 1.0 = nonaktif (jangan wajibkan)
    gmgn_max_insider_rate: float = 1.0       # rat_trader_rate; 1.0 = nonaktif

    # --- Risk management (ACTIVE) ---
    sl_pct: float = 35.0                     # stop loss dari avg entry (volatilitas memecoin)
    tp1_pct: float = 40.0                    # TP1: jual 40% posisi
    tp2_pct: float = 80.0                    # TP2: jual 30%
    tp3_pct: float = 150.0                   # TP3: sisanya
    tp1_close_frac: float = 0.40
    tp2_close_frac: float = 0.30
    max_holding_polls: int = 60              # time stop (60 poll x interval)

    # --- Dead / death spiral ---
    dead_liquidity_usd: float = 3_000.0
    dead_volume_usd: float = 500.0
    dead_volume_bars: int = 10

    # --- Paper execution ---
    capital_usd: float = 1_000.0
    fee_bps: float = 25.0                    # 0.25% pool fee (PumpSwap/Raydium)
    slippage_bps: float = 150.0              # 1.5% slippage (memecoin tipis)
    gas_usd: float = 0.02                    # SOL gas nominal

    # poll interval default (detik) — dipakai time stop & logging
    poll_interval_s: float = 300.0

    # alamat API (data-source isolation: hanya data.py yang boleh akses)
    geckoterminal_base: str = "https://api.geckoterminal.com/api/v2"
    birdeye_base: str = "https://public-api.birdeye.so"

    @classmethod
    def from_settings(cls, **overrides) -> "TrenchesConfig":
        """Override sebagian field tanpa mengubah default."""
        defaults = {f.name: f.default for f in dataclasses.fields(cls)}
        defaults.update(overrides)
        return cls(**defaults)

    @property
    def round_trip_cost_pct(self) -> float:
        """Estimasi biaya round-trip dalam persen harga (utk validasi TP > cost)."""
        return (self.fee_bps * 2 + self.slippage_bps * 2) / 100.0


@dataclass
class MachineMetrics:
    """Counter internal utk laporan & test (di-reset per token)."""
    transitions: list[str] = field(default_factory=list)
    new_low_count: int = 0
    absorb_candidates: int = 0
    notes: list[str] = field(default_factory=list)
