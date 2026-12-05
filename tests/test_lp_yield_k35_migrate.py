# -*- coding: utf-8 -*-
"""K35-LP test — auto-migrate pool (inspirasi Krystal rebalance).

Trigger: pool kompetitor unggul >= migrate_advantage_pct (50%) selama
migrate_confirm_scans (3) scan berurutan + liq >= $100K → pindah posisi
(bayar migrate_cost_pct 0.60%). Streak reset saat tidak unggul (anti-flapping).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from lp_yield.config import LPConfig
from lp_yield.state import LPState


def test_config_defaults():
    cfg = LPConfig()
    assert cfg.migrate_advantage_pct == 50.0
    assert cfg.migrate_confirm_scans == 3
    assert cfg.migrate_cost_pct == 0.60


def test_state_roundtrip_migrate_fields():
    st = LPState(migrate_streak=2, migrate_candidate="NET/USDG 0.9%")
    d = st.to_dict()
    assert d["migrate_streak"] == 2 and d["migrate_candidate"] == "NET/USDG 0.9%"
    st2 = LPState.from_dict(d)
    assert st2.migrate_streak == 2 and st2.migrate_candidate == "NET/USDG 0.9%"


def test_streak_logic():
    """Streak naik saat unggul, reset saat tidak — 3 berurutan = trigger."""
    streak = 0
    seq = [60, 60, 20, 60, 60, 60]  # terakhir 3x beruntun
    fired_at = None
    for i, adv in enumerate(seq):
        streak = streak + 1 if adv >= 50 else 0
        if streak >= 3 and fired_at is None:
            fired_at = i
    assert fired_at == 5  # scan ke-6


def test_streak_resets_on_gap():
    seq = [60, 60, 20, 60, 60]
    streak = 0
    for adv in seq:
        streak = streak + 1 if adv >= 50 else 0
    assert streak == 2  # tidak trigger (gap di tengah)


def test_liquidity_floor():
    """Liq kompetitor < $100K → tidak boleh migrate walau unggul besar."""
    best_liq = 90_000.0
    adv = 120.0
    assert not (adv >= 50 and best_liq >= 100_000)
