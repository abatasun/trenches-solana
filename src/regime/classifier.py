"""Regime classifier v2 — pure fungsi dari TokenState (data faktual).

Urutan evaluasi: D → C → B → A (spesifik dulu). Deterministik.
"""
from __future__ import annotations

REGIME_D = "D_MIGRATED"
REGIME_C = "C_POSTPUMP"
REGIME_B = "B_MOMENTUM"
REGIME_A = "A_EARLY"
REGIME_DEAD = "DEAD"


def _retrace_threshold(mcap_usd: float, major_th: float, micro_th: float) -> float:
    """Regime C threshold retrace tergantung kelas mcap (dari backtest 31/08)."""
    return major_th if mcap_usd >= major_mcap_const() else micro_th


def major_mcap_const() -> float:
    return 50_000_000.0


def classify(st, cfg) -> str:
    """Klasifikasi regime. st = TokenState, cfg = RegimeConfig. Pure."""
    # DEAD: volume collapse (market hilang)
    if st.vol_collapsed():
        return REGIME_DEAD

    # D. MIGRATED — paling spesifik: sudah migrasi bonding curve → AMM
    if st.migrated:
        return REGIME_D

    # C. POST-PUMP — retrace dari peak 48h melewati threshold kelasnya
    retr = st.retrace_from_peak_pct()
    if retr is not None and abs(retr) >= _retrace_threshold(
            st.mcap_usd, cfg.c_major_retrace, cfg.c_micro_retrace):
        return REGIME_C

    # B. MOMENTUM — demand hidup (PDF bab 24 #2: Volume↑ Holders↑ Liquidity↑ Price reclaim)
    if (st.vol_expanding() and st.liq_rising() and st.holders_rising()
            and st.close_near_peak(cfg.mom_close_near_peak_pct / 100)):
        return REGIME_B

    # A. EARLY — token muda microcap
    age = st.age_s()
    if age is not None and age <= cfg.early_max_age_s and st.mcap_usd <= cfg.early_max_mcap:
        return REGIME_A

    # fallback: token tua tanpa sinyal kuat → B kalau dekat peak DAN holders tidak terbukti turun
    holders_fail = (bool(st.holders_history)
                    and len([x for x in st.holders_history if x]) >= 3
                    and not st.holders_rising())
    if retr is not None and not holders_fail and st.close_near_peak(cfg.mom_close_near_peak_pct / 100):
        return REGIME_B
    if retr is not None and abs(retr) >= cfg.c_micro_retrace * 0.5:
        return REGIME_C

    # default terakhir: momentum watcher — TAPI PDF bab 24 #2: holders ↑ wajib.
    # holders terbukti TIDAK naik → tidak boleh B (blok fallback B).
    if st.holders_history and len([x for x in st.holders_history if x]) >= 3 \
            and not st.holders_rising():
        return REGIME_C  # retrace dalam tanpa demand = post-pump
    return REGIME_B
