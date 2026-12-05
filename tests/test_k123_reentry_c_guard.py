# -*- coding: utf-8 -*-
"""K123 test — guard re-entry C_POSTPUMP (run-minus >=2 & exit <12j).

OOS split-waktu 26/10 (_oos_reentry_c_guard.py, split = median ts entry C
12/09): R=2/C=12j set-terblokir S1 -1.309$ & S2 -392$ (kedua sisi rugi ->
gate menguntungkan). R=1 GAGAL OOS (S2 +1.791$ = memotong winner) → run_min=2.
Kasus pemicu: 0x985ff6 6x entry 34j (1W/5L) 24-25/10.
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.base import Event


def _ev(kind="BUY", regime="C_POSTPUMP", price=1.0):
    return Event(kind=kind, price=price, regime=regime, msg="t")


def _rec(tok, pct, age_h):
    engine._record_exit_for_cooldown(tok, pct, ts=time.time() - age_h * 3600)


def setup_function(fn):
    engine._C_RECENT_RUNS.clear()
    engine._RECENT_EXITS.clear()


def test_k123_blocks_run2_minus_recent():
    _rec("tokc123", -12.0, 1.0)
    _rec("tokc123", -13.0, 0.5)
    out = engine._apply_cooldown_c_gate(_ev("BUY", "C_POSTPUMP"), "tokc123")
    assert out.kind == "NOTE", out
    assert "K123" in out.msg and "run 2x" in out.msg


def test_k123_run1_tidak_diblok():
    """R=1 GAGAL OOS (S2 +1.791$) → satu minus saja TIDAK boleh memblokir."""
    _rec("tokc123", -12.0, 1.0)
    out = engine._apply_cooldown_c_gate(_ev("BUY", "C_POSTPUMP"), "tokc123")
    assert out.kind == "BUY", out


def test_k123_cooldown_kedaluwarsa_lolos():
    _rec("tokc123", -12.0, 13.0)
    _rec("tokc123", -13.0, 12.5)
    out = engine._apply_cooldown_c_gate(_ev("BUY", "C_POSTPUMP"), "tokc123")
    assert out.kind == "BUY", out


def test_k123_exit_profit_reset_run():
    """Exit profit memutus run (0x985ff6: W di antara L tidak menaikkan run)."""
    _rec("tokc123", -12.0, 3.0)
    _rec("tokc123", 32.0, 2.0)      # win -> run reset
    _rec("tokc123", -13.0, 1.0)     # run=1
    out = engine._apply_cooldown_c_gate(_ev("BUY", "C_POSTPUMP"), "tokc123")
    assert out.kind == "BUY", out


def test_k123_gap_24j_reset_run():
    """Exit berikutnya >24j dari sebelumnya = run mulai dari 1 lagi."""
    _rec("tokc123", -12.0, 30.0)
    _rec("tokc123", -13.0, 1.0)     # gap >24j -> run=1
    out = engine._apply_cooldown_c_gate(_ev("BUY", "C_POSTPUMP"), "tokc123")
    assert out.kind == "BUY", out


def test_k123_hanya_regime_c():
    """Guard C tidak boleh menyentuh lane lain (D punya K11 sendiri)."""
    _rec("tokc123", -12.0, 1.0)
    _rec("tokc123", -13.0, 0.5)
    out_d = engine._apply_cooldown_c_gate(_ev("BUY", "D_MIGRATED"), "tokc123")
    out_b = engine._apply_cooldown_c_gate(_ev("BUY", "B_MOMENTUM"), "tokc123")
    out_s = engine._apply_cooldown_c_gate(_ev("SELL", "C_POSTPUMP"), "tokc123")
    assert out_d.kind == "BUY" and out_b.kind == "BUY" and out_s.kind == "SELL"


def test_k123_tanpa_riwayat_lolos():
    out = engine._apply_cooldown_c_gate(_ev("BUY", "C_POSTPUMP"), "unknown")
    assert out.kind == "BUY"


def test_k123_tracker_dari_record_exit():
    """_record_exit_for_cooldown harus mengisi tracker C (satu sumber event)."""
    _rec("tokc123", -12.0, 2.0)
    _rec("tokc123", -13.0, 1.0)
    rec = engine._C_RECENT_RUNS["tokc123"]
    assert rec["run"] == 2 and rec["last_pct"] == -13.0


def test_k123_restore_dari_jurnal(tmp_path, monkeypatch):
    """_c_runs_restore membaca SELL jurnal (urut ts), baris korup dibuang."""
    import csv
    j = tmp_path / "regime_journal.csv"
    t0 = time.time() - 3600
    with open(j, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ts", "token", "event_kind", "outcome_pct", "usd"])
        w.writerow([int(t0 - 7200), "0xabc", "SELL", "-12.0", "-12"])
        w.writerow([int(t0 - 3600), "0xabc", "SELL", "-13.0", "-13"])
        w.writerow([int(t0), "0xabc", "SELL", "999999", "junk"])   # korup K71e
    monkeypatch.setattr(engine, "ROOT", tmp_path)
    engine._c_runs_restore(str(j))
    rec = engine._C_RECENT_RUNS["0xabc"]
    assert rec["run"] == 2


def test_k123_gate_aktif_via_config_flag():
    """Flag reentry_c_guard=True (default config) → gate terpasang di run_forever."""
    from regime.config import RegimeConfig
    cfg = RegimeConfig()
    assert cfg.reentry_c_guard is True
    # dan getattr-path di main loop konsisten dgn flag
    assert getattr(cfg, "reentry_c_guard", False) is True
