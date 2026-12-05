# -*- coding: utf-8 -*-
"""K71d regression: watchdog anti-race 20s re-check.
Pastikan _engine_alive + sleep re-check tidak launch dobel saat
engine muncul kembali dalam window restart manual."""
import sys
sys.path.insert(0, r"C:/Users/akunp/AppData/Local/hermes/scripts")

def test_watchdog_has_anti_race():
    src = open(r"C:/Users/akunp/AppData/Local/hermes/scripts/regime_watchdog.py",
               encoding="utf-8", errors="ignore").read()
    assert "time.sleep(20)" in src, "anti-race sleep(20) hilang"
    assert src.count("_engine_alive()") >= 2, "re-check _engine_alive hilang"
    assert "JANGAN launch dobel" in src, "guard message hilang"

def test_engine_single_source_of_truth():
    # config flags terkunci (K71c batch)
    cfg = open(r"C:/Users/akunp/.cursor/projects/empty-window/trenches-playbook-bot/src/regime/config.py",
               encoding="utf-8", errors="ignore").read()
    assert "b_mom_entry_disabled: bool = True" in cfg
    assert "early_sl_pct: float = -25.0" in cfg
    assert "c_max_hold_bars: int = 24" in cfg
    assert "k68_enabled: bool = False" in cfg

def test_watchdog_stale_threshold_75m():
    """K71g: STALE_S 75 menit (tick 60m + buffer) — mencegah false-alarm."""
    src = open(r"C:/Users/akunp/AppData/Local/hermes/scripts/regime_watchdog.py",
               encoding="utf-8", errors="ignore").read()
    assert "STALE_S = 75 * 60" in src, "STALE_S 75m hilang"
    assert "20 * 60" not in src, "STALE_S lama 20m masih ada"
