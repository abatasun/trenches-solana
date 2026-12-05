# -*- coding: utf-8 -*-
"""K113 test (24/10) — arm mcap gate K23 jadi flag b_quality_mcap_gate.

Keputusan operator: matikan arm mcap B quality karena jaring risiko kini
berlapis (sizing tier K104: mcap kecil = size $10; TP tier; SL regime).
Arm vol_ratio K23 TETAP ON (8/8 loss dgn vol_ratio < 1.0, kasus 0x714442).
Jalur lama tetap diuji via dataclasses.replace(b_quality_mcap_gate=True).
"""
import os
import sys
from dataclasses import replace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.base import Event
from regime.config import RegimeConfig


def _ev(kind="BUY", regime="B_MOMENTUM", price=1.0):
    return Event(kind=kind, price=price, regime=regime, msg="t")


def test_k113_default_flag_off():
    """Flag baru default False di config."""
    assert RegimeConfig.b_quality_mcap_gate is False


def test_k113_mcap_arm_skipped_when_flag_off():
    """mcap $0.1M < $5M TIDAK diblok lagi (kasus log 0x6adb9c)."""
    out = engine._apply_b_quality_gate(_ev(), mcap_usd=1.0e5, vol_ratio=1.5,
                                       mcap_gate=False)
    assert out.kind == "BUY", out


def test_k113_vol_ratio_arm_still_blocks():
    """Arm vol_ratio TETAP memblok meski arm mcap off."""
    out = engine._apply_b_quality_gate(_ev(), mcap_usd=30e6, vol_ratio=0.72,
                                       mcap_gate=False)
    assert out.kind == "NOTE", out
    assert "vol_ratio" in out.msg


def test_k113_mcap_arm_blocks_when_flag_on():
    """Jalur lama (rollback) tetap diuji: flag on = blok mcap mikro."""
    out = engine._apply_b_quality_gate(_ev(), mcap_usd=2.3e6, vol_ratio=1.5,
                                       mcap_gate=True)
    assert out.kind == "NOTE", out
    assert "mcap" in out.msg


def test_k113_wiring_reads_cfg_flag():
    """Wiring loop utama membaca cfg.b_quality_mcap_gate (getattr dgn
    fallback True = fail-closed ke jalur lama bila field hilang)."""
    import inspect
    src = inspect.getsource(engine)
    assert 'b_quality_mcap_gate' in src
    assert 'mcap_gate=bool(getattr(cfg, "b_quality_mcap_gate", True))' in src


def test_k113_config_documents_rollback():
    """Dokumentasi rollback ada di config."""
    import regime.config as cfgmod
    src = inspect.getsource(cfgmod) if False else open(
        cfgmod.__file__, encoding="utf-8").read()
    assert "b_quality_mcap_gate=True + restart" in src

