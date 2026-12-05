# -*- coding: utf-8 -*-
"""K168 (11/11) — Guard liquidity ghost di estimate_cost_pct.

Latar: baris 0x52f380 (27/10 17:34) xc=1752,89% — snapshot liq sesaat ~$54
padahal state stabil $106k → impact 946/54*100 meledak → bias pnl_net +$935.
Kontrak:
  * impact <= 100% -> formula lama 0.3 + impact (perilaku tak berubah)
  * impact > 100%  -> 1.8 (lantai exit: fee 0.3 + slip 1.5) — liq invalid
  * liq <= 0 / None -> 0.3 (perilaku lama: impact 0)
  * NaN usd/liq -> tak raise
"""
import sys
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime.engine import estimate_cost_pct as ecp  # noqa: E402


def test_normal_unchanged():
    # usd 1000, liq 100k -> impact 1% -> 1.3 (formula lama)
    assert abs(ecp(1000.0, 100_000.0) - 1.3) < 1e-9


def test_liq_zero_or_none_old_behavior():
    assert ecp(1000.0, 0) == 0.3
    assert ecp(1000.0, None) == 0.3


def test_ghost_liq_capped():
    # kasus riil: proceeds 946, liq ghost ~54 -> impact 1752% -> cap 1.8
    assert ecp(946.0, 54.0) == 1.8
    # tepat di ambang: impact 100 -> 100.3 (belum cap); 100.1 -> cap
    assert abs(ecp(100_000.0, 100_000.0) - (0.3 + 100.0)) < 1e-9
    assert ecp(1_000.0, 0.999) == 1.8


def test_nan_safe():
    import math
    assert math.isnan(ecp(float("nan"), 1000.0)) or ecp(float("nan"), 1000.0) > 0
    # NaN liq -> `liq > 0` False -> impact 0 -> 0.3
    assert ecp(100.0, float("nan")) == 0.3
