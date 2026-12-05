"""Major Dip Reclaim — bot ke-7: playbook pump-reclaim untuk token MAJOR.

Bedanya dgn trenches (MICRO):
  - Parameter dalam persen lebih kecil (volatilitas major lebih rendah):
    pump >=30% / retrace >=15% / absorb 3 bar 4h / TP +15% / SL -15% / max hold 7 hari
  - Gate umur TIDAK berlaku (target justru pool tua/major)
  - Universe: pool RH mcap > $50M & liq > $500K (dexscreener discovery)

Struktur mengikuti pola lp_yield (config/state/math/runner/cli terpisah, FROZEN param).
"""
from .config import MDConfig
