# -*- coding: utf-8 -*-
"""K11 test — cooldown re-entry D + market-regime gate.

Bukti K8 (02/09): re-entry D round>=2 = 0W/6L avg -17,7%; dump global mcap
-3,9% → 15 loss beruntun. Fix keputusan user: (i) cooldown re-entry D 12j
pasca exit minus; (ii) pause entry semua regime saat global mcap 24h < -3%.
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.base import Event


def _ev(kind="BUY", regime="D_MIGRATED", price=1.0):
    return Event(kind=kind, price=price, regime=regime, msg="t")


def test_cooldown_blocks_recent_loss_d():
    engine._RECENT_EXITS.clear()
    engine._record_exit_for_cooldown("tok123", -20.0, ts=time.time() - 3600)
    out = engine._apply_cooldown_d_gate(_ev("BUY", "D_MIGRATED"), "tok123")
    assert out.kind == "NOTE", out
    assert "cooldown" in out.msg


def test_cooldown_expired_allows():
    engine._RECENT_EXITS.clear()
    engine._record_exit_for_cooldown("tok123", -20.0, ts=time.time() - 13 * 3600)
    out = engine._apply_cooldown_d_gate(_ev("BUY", "D_MIGRATED"), "tok123")
    assert out.kind == "BUY", out


def test_cooldown_profit_exit_allows():
    """PONS round-2 +9,2% — exit profit boleh re-entry."""
    engine._RECENT_EXITS.clear()
    engine._record_exit_for_cooldown("tok123", 9.2, ts=time.time() - 600)
    out = engine._apply_cooldown_d_gate(_ev("BUY", "D_MIGRATED"), "tok123")
    assert out.kind == "BUY", out


def test_cooldown_only_regime_d():
    """C_POSTPUMP re-entry terbukti profit (RAM 2x TP) — tidak boleh diblok."""
    engine._RECENT_EXITS.clear()
    engine._record_exit_for_cooldown("tok123", -20.0, ts=time.time() - 600)
    out = engine._apply_cooldown_d_gate(_ev("BUY", "C_POSTPUMP"), "tok123")
    assert out.kind == "BUY", out


def test_cooldown_no_history():
    engine._RECENT_EXITS.clear()
    out = engine._apply_cooldown_d_gate(_ev("BUY", "D_MIGRATED"), "unknown")
    assert out.kind == "BUY"


def test_market_gate_blocks_on_dump():
    out = engine._apply_market_gate(_ev("BUY", "C_POSTPUMP"), -3.9)
    assert out.kind == "NOTE", out
    assert "dump" in out.msg


def test_market_gate_allows_normal():
    out = engine._apply_market_gate(_ev("BUY", "C_POSTPUMP"), +1.2)
    assert out.kind == "BUY", out


def test_market_gate_boundary():
    out = engine._apply_market_gate(_ev("BUY"), -3.0)  # tepat ambang = bukan di bawah
    assert out.kind == "BUY", out
    out2 = engine._apply_market_gate(_ev("BUY"), -3.1)
    assert out2.kind == "NOTE"


def test_market_gate_none_fails_open():
    """API gagal → None → lolos (fail-open, jangan matikan bot)."""
    out = engine._apply_market_gate(_ev("BUY"), None)
    assert out.kind == "BUY", out


def test_market_gate_sell_passthrough():
    out = engine._apply_market_gate(_ev("SELL"), -10.0)
    assert out.kind == "SELL", out


# ── [K202 28/11] lock eksperimen operator (3-7 hari) ─────────────────────────
# Floor K122 + gate dump global K11(ii) DIMATIKAN untuk pengukuran forward.
# Anti-rollback senyap: kalau flag balik ke True tanpa niat, test ini meledak.
def test_k202_experiment_flags_off():
    from regime.config import RegimeConfig as _C
    cfg = _C()
    assert getattr(cfg, "mcap_floor_all_regimes", True) is False, \
        "K202: eksperimen floor OFF — balikkan hanya atas perintah operator"
    assert getattr(cfg, "market_dump_gate_enabled", True) is False, \
        "K202: eksperimen dump-gate OFF — balikkan hanya atas perintah operator"
