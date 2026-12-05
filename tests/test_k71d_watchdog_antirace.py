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
    # config flags — di-update per keputusan gate (K71c batch; K105/K106/K107 24/10):
    # K105: b_mom & c entry dinyalakan lagi (operator); K107: k68 fast-trail AKTIF.
    # Yang dikunci di sini: flag HARUS konsisten dgn keputusan terakhir, mencegah
    # rollback senyap lewat edit manual tanpa tes.
    cfg = open(r"D:/bots/trenches-playbook-bot/src/regime/config.py",
               encoding="utf-8", errors="ignore").read()
    assert "b_mom_entry_disabled: bool = False" in cfg   # K105
    assert "c_entry_disabled: bool = False" in cfg       # K105
    assert "k68_enabled: bool = True" in cfg             # K107
    assert "early_sl_pct: float = -25.0" in cfg
    assert "c_max_hold_bars: int = 24" in cfg
    # K106 map b: TP tier 40/20/10/5; [K142 04/11] ladder sizing 50/100/500/1k
    assert "(10_000.0,     50.0,  40.0)" in cfg
    assert "(10_000_000.0, 1000.0,  5.0)" in cfg
    # K108 (24/10, keputusan operator): K89 mcap gate OFF + K81 re-entry cooldown OFF.
    # C entry sekarang diproteksi tier K104 (band <$500K sizing $100) bukan mcap gate.
    # K109/K110/K111 (24/10): guard C di-port all-regime (night/fomo/cutloss flag
    # True); K90 quality & K92 night DIMATIKAN (saklar master di engine.py).
    assert "c_entry_min_mcap: float = 0.0" in cfg        # K89 off
    assert "night_gate_all_regimes: bool = True" in cfg  # K109
    assert "fomo_band_all_regimes: bool = True" in cfg   # K109
    assert "cutloss_all_regimes: bool = True" in cfg     # K109
    assert "cutloss_enabled: bool = False" in cfg        # K112
    eng = open(r"D:/bots/trenches-playbook-bot/src/regime/engine.py",
               encoding="utf-8", errors="ignore").read()
    assert "REENTRY_COOLDOWN_S = 0.0" in eng             # K81 off
    assert "if cooldown_s <= 0:" in eng                  # guard no-op ada
    assert "K90_ENABLED = False" in eng                  # K110
    assert "C_NIGHT_ENABLED = False" in eng              # K111

def test_watchdog_stale_threshold_75m():
    """K71g: STALE_S 75 menit (tick 60m + buffer) — mencegah false-alarm."""
    src = open(r"C:/Users/akunp/AppData/Local/hermes/scripts/regime_watchdog.py",
               encoding="utf-8", errors="ignore").read()
    assert "STALE_S = 75 * 60" in src, "STALE_S 75m hilang"
    assert "20 * 60" not in src, "STALE_S lama 20m masih ada"
