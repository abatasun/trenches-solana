# -*- coding: utf-8 -*-
"""K71e regression: unit-sanity guard pada SELL mirror.
|outcome| > 10000% = px fetch mismatch → outcome/pnl dibatalkan (0)
+ msg flag UNIT-SANITY. Mencegah 1 baris korup merusak laporan."""
import sys
sys.path.insert(0, r"D:/bots/trenches-playbook-bot/src")
sys.path.insert(0, r"D:/bots/trenches-playbook-bot/src/follower")

# [09/10] Path diperbaiki: lokasi lama `.cursor/projects/empty-window/...`
# = staging yang sudah di-retire (module aktif ada di repo src/follower/).


def test_unit_sanity_guard_exists():
    src = open(r"D:/bots/trenches-playbook-bot/src/follower/paper_follower.py",
               encoding="utf-8", errors="ignore").read()
    assert "UNIT-SANITY" in src, "guard unit-sanity hilang"
    assert "abs(outcome) > 10000" in src, "threshold ±10000% hilang"


def test_insider_sniper_timeout_caught():
    src = open(r"D:/bots/trenches-playbook-bot/src/follower/insider_sniper.py",
               encoding="utf-8", errors="ignore").read()
    assert "TimeoutExpired" in src, "gmgn_json harus catch TimeoutExpired"
