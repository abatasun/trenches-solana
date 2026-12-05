"""Regime-Aware Engine — SATU bot utuh sesuai The Trenches Playbook (mage).

Filosofi (PDF bab 3 + 23): 4 regime adalah klasifikasi per token yang berubah
seiring waktu. SATU pipeline: DISCOVERY → CLASSIFY → PER-REGIME STRATEGY →
JOURNAL → BACKTEST. Ini bukan N bot — ini satu mesin dengan otak regime.

Regime (urutan evaluasi: D → C → B → A, spesifik dulu):
  D. MIGRATED   — launchpad→AMM, demand bertahan (trailing 20%/SL20/14d)
  C. POST-PUMP  — retrace >= th_regime, absorb, reclaim (param per kelas mcap)
  B. MOMENTUM   — demand hidup: vol/holders/liq naik, close >90% peak
  A. EARLY      — umur <72j & mcap <$5M (trenches param FROZEN)
"""
from .config import RegimeConfig
