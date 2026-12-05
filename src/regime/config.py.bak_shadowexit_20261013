"""Regime engine config — SATU bot utuh, parameter per regime (FROZEN)."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class RegimeConfig:
    network: str = "robinhood"

    # --- universe gate (semua regime) ---
    min_liquidity_usd: float = 5_000.0
    min_mcap_usd: float = 50_000_000.0  # utk discover_major_pools (Regime C-MAJOR)
    # --- K33/R1 (10/10): cap price-impact ENTRY (bukan liq, bukan gate distribusi) ---
    # Relasi: est_impact = usd/(2*liq)*100 ; ec = 0.3 + 2*est_impact.
    # Cap 5,0% (lama) → ec sah s/d ~10,3% (lihat 52 close ec>=5% Σ−$3.150).
    # Cap 1,1% ⟺ ec <= 2,5% → satu-satunya ambang yg OOS-positif di DUA dataset
    # (replay OOS path-sama + jurnal-wide sidecar-aware n=429; Okt n=36 Σ+$932 vs
    # baseline −$265). Naikkan nilai = longgarkan. Rollback = 1 konstanta + restart.
    # Alat bukti: tools/entry_cost_ab_replay.py | tes: tests/test_k33_impact_config.py
    max_impact_pct: float = 1.1

    # --- Regime A: EARLY DISCOVERY (umur <72j & mcap <$5M) — trenches FROZEN ---
    early_max_age_s: float = 72 * 3600.0
    early_max_mcap: float = 5_000_000.0
    early_pump_pct: float = 100.0
    early_retrace_pct: float = 30.0
    early_absorb_bars: int = 8
    early_tp_pct: tuple = (40.0, 80.0, 150.0)
    early_sl_pct: float = -25.0              # K68: -35 terlalu dalam utk age<7d (MM -88.6%)
    b_mom_entry_disabled: bool = True
    k68_enabled: bool = False        # K71c: flip-on SETELAH evaluasi #2 OK
    k68_fast_peak_bars: int = 2      # peak <=2 bar = fast pump
    k68_fast_trail_pct: float = 8.0  # trailing agresif utk fast peak (dari 15)   # K71b: B_MOM exit-only (RKST -100% x3)

    # --- Regime B: MOMENTUM CONTINUATION (prioritas #2 mage, bab 24) ---
    mom_close_near_peak_pct: float = 90.0     # close > peak*90%
    mom_vol_expand: float = 1.2              # vol 3 bar > avg*1.2
    mom_liq_rising_bars: int = 2             # liq naik 2 bar berturut
    mom_trail_pct: float = 15.0              # trailing stop 15% dari peak-after-entry
    mom_sl_pct: float = -15.0                # hard SL
    mom_max_hold_bars: int = 84              # 14 hari (bar 4h)

    # --- Regime C: POST-PUMP (param per kelas mcap; backtest 31/08) ---
    c_major_mcap: float = 50_000_000.0
    c_micro_pump: float = 100.0
    c_micro_retrace: float = 30.0
    c_micro_tp: float = 40.0
    c_micro_sl: float = -35.0
    c_major_pump: float = 30.0
    c_major_retrace: float = 15.0
    c_major_tp: float = 15.0
    c_major_sl: float = -15.0
    c_absorb_bars: int = 3                   # bar 4h
    c_max_hold_bars: int = 24                # K71c: 4 hari (was 42/7d — floating terbukti merah -6.7% avg)
    # K45: cut-loss dini — posisi C yang setelah 2 bar belum pernah +10% → exit -12%.
    # [D3 09/10] Klaim lama "hemat cut dini ~$3.220" sudah MATI — basisnya LABEL, bukan fill.
    # Ablasi fill-based: Σ(fill − label) famili stop = −$1.095 → cut ≈ SL yang ia cegah (K13b).
    # Yang bocor bukan gate-nya tapi LATENSI deteksi (cut hanya dievaluasi di on_bar 4 jam →
    # fill sudah pergi). JANGAN disable; latensi diukur forward oleh tools/shadow_latency_probe.py.
    c_cutloss_bars: int = 2                 # umur minimum sebelum evaluasi
    c_cutloss_mfe_pct: float = 10.0         # MFE threshold: belum pernah +10%
    c_cutloss_exit_pct: float = 12.0        # exit di -12% (bukan tunggu SL -35%)
    # K89 (26/09): mcap gate entry C — journal Sept n=312: mcap <$164K WR 14% (-$16.7K),
    # $170K-1M WR 31% (breakeven), >$1M WR 47% (+$5.4K). Gate $500K = buffer di atas
    # band bocor; hanya blok entry BARU, posisi terbuka tetap dikelola.
    c_entry_min_mcap: float = 500_000.0
    # K30 (04/09): swap exit style — hasil A/B counterfactual MFE:
    # C: TP+40 fixed -\$1.781 vs trailing 20% +\$3.960 (n=60, MFE-based, discounted)
    # B: 0 TP hit, trailing saja -\$646 → tambah TP +30% (sim +\$724)
    # D: TP +40% opsional (sim +\$1.100) — trailing tetap
    c_trail_pct: float = 15.0              # K42: 20→15 (sim 187 trade: C +$502 vs +$292; MFE p50=33 deket trail lama)              # C trailing 20% dari peak (menggantikan TP-only)
    c_tp_keep: float = 40.0                # C TP tetap: high >= tp → exit (lompatan cepat)
    mom_tp_pct: float = 30.0               # B TP +30% fixed (mengunci satu-bar pump)
    d_tp_pct: float = 40.0                 # D TP +40% fixed (trailing tetap)

    # --- Regime D: MIGRATED (launchpad→AMM, demand bertahan) ---
    d_demand_hold_bars: int = 3              # close > migration*0.95, vol tidak collapse
    d_trail_pct: float = 15.0                # K-P2 09/10: 20→15 (replay A/B path-sama OOS: D Sep p=0,008 / Okt p=0,029; alat tools/trail_ab_replay.py)
    d_sl_pct: float = -20.0
    # --- [C 07/10] K97: gate basis ENTRY vs harga PASAR (DexScreener) ---
    gate_entry_enforce: bool = False   # False = SHADOW (catat saja, entry tetap jalan)
    gate_dev_pct: float = 5.0          # ambang |dev| basis vs pool bot (%)
    # --- [A 07/10] LANE SHADOW C_POSTPUMP ---
    # True = entry C TIDAK dieksekusi; posisinya tetap dilacak di lane terpisah
    # (state field `shadow_pos` + logs/regime_shadow_journal.csv) supaya ledger
    # yang dieksekusi bersih (D-only) sementara data C tetap terkumpul.
    # Rollback: set False + restart (satu flag).
    c_entry_disabled: bool = True   # [A 07/10 AKTIF] entry C ditahan → lane shadow
    d_max_hold_bars: int = 84                # 14 hari

    # --- eksekusi ---
    capital_usd: float = 1_000.0
    # K82 (18/09): sizing framework — parameter siap, NILAI TIDAK DIUBAH.
    # Sizing/max-open tuning DITUNDA sampai ≥1 minggu data post-K81
    # (jangan optimasi 2 variabel sekaligus dgn data pre-K81).
    max_open_positions: int = 30            # batas posisi paralel (belum di-enforce sebelumnya!)
    sizing_mode: str = "flat"               # "flat" | "compound" (compound = hasil di-rollover)
    sizing_min_capital: float = 1_000.0     # saldo minimum utk entry baru (mode compound)
    # K85 (18/09): real-time SL watch — cek harga open positions antar-bar.
    # Celah intra-bar crash: 39 posisi (10.8%) loss > SL, -$17.5K vs -$11.6K
    # kalau SL tepat → +$5.991. Interval 180s (hemat API, cukup cepat vs crash).
    k85_watch_interval_s: float = 180.0
    interval_s: float = 4 * 3600.0           # bar 4h
    geckoterminal_base: str = "https://api.geckoterminal.com/api/v2"

    # --- [C3 10/10] shadow harga on-chain (BACA-SAJA, nol gate) ---
    # Mengisi kolom aditif jurnal (px_onchain/dev_onchain_pct/dev_usd_pct/
    # onchain_kind/onchain_block/onchain_hash/onchain_verdict) + append
    # logs/regime_onchain_shadow.jsonl. Rollback: set False + restart (1 flag).
    # Jatah waktu/siklus dibatasi supaya loop trading tak pernah tersandera RPC.
    shadow_onchain_enabled: bool = True
    shadow_onchain_budget_s: float = 30.0     # total detik baca RPC per siklus
    shadow_onchain_ttl_s: float = 900.0       # umur sampel yg masih boleh ditempel ke jurnal
    shadow_onchain_timeout_s: float = 6.0     # timeout per HTTP RPC
    shadow_onchain_token_meta: str = ""       # path cache decimals/symbol ("" = default)

    # --- [C4 10/10] kedalaman/impact dari replay log `Swap` (BACA-SAJA, nol gate) ---
    # Aditif ke logs/regime_onchain_shadow.jsonl saja (skema jurnal TIDAK berubah).
    # Default False: wajib restart untuk menyalakan. Rollback: False + restart.
    shadow_depth_enabled: bool = True          # [C4 10/10 AKTIF: restart utk aktif]
