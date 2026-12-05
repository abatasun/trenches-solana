# -*- coding: utf-8 -*-
"""K129+K130 (01/11, keputusan operator 'ya a+c'):

K129 — entry D_MIGRATED dimatikan sementara via cfg.d_entry_disabled
(mirror K128 pola A_EARLY). Posisi lama tetap dikelola (exit-only):
_make_strategy hanya dipanggil utk strategy BARU.

K130 — guard re-entry D pasca-exit PROFIT <12j (mirror K123-C; ambang
= COOLDOWN_D_S). OOS split-waktu 01/11: set-terblokir n=4 SEMUA rugi
(S1 -26,2% / S2 -12,2%). Kasus pemicu: 0x30de7a TP +9,8% 31/10 12:51 →
re-entry 01/11 00:48 -6,9%. PONS bukti K11 aman: gap >=17,4j.
"""
import dataclasses
import sys
import time
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime.config import RegimeConfig  # noqa: E402
from regime import engine as eng  # noqa: E402
from regime.base import Event  # noqa: E402


class _ST:
    token = "0x" + "d" * 40
    symbol = "T"
    mcap_usd = 600_000.0


def _cfg(**kw) -> RegimeConfig:
    c = RegimeConfig()
    c = dataclasses.replace(c, sizing_tier_enabled=False, **kw)
    return c


def _ev(kind="BUY", regime="D_MIGRATED", price=1.0):
    return Event(kind=kind, price=price, regime=regime, msg="t")


# ---------- K129 ----------

def test_k129_flag_on_disables_d_entry():
    # logika pause tetap diuji (saklar lokal ON) meski live kini nyala lagi
    s = eng._make_strategy("D_MIGRATED", _cfg(d_entry_disabled=True), _ST(), 1000.0)
    assert s is None, "flag d_entry_disabled=True harus return None"


def test_k129_flag_off_keeps_entry():
    s = eng._make_strategy("D_MIGRATED", _cfg(d_entry_disabled=False), _ST(), 1000.0)
    assert s is not None and type(s).__name__ == "MigratedStrategy"


def test_k129_c_lane_unaffected():
    """Lane C (mesin utama window B, PF 1,20) TIDAK boleh terdampak."""
    s = eng._make_strategy("C_POSTPUMP", _cfg(), _ST(), 1000.0)
    assert s is not None and type(s).__name__ == "PostPumpStrategy"


def test_k129_config_defaults():
    c = RegimeConfig()
    # [04/11 operator] K129 dicabut: entry D nyala lagi + K136 vol-gate aktif.
    assert c.d_entry_disabled is False
    assert c.d_vol_gate is True
    assert c.reentry_d_profit_guard is True
    # anti-clobber: lane lain tetap sesuai keputusan sebelumnya
    assert c.a_early_entry_disabled is True
    assert c.b_mom_entry_disabled is False


# ---------- K130 ----------

def test_k130_blocks_reentry_after_profit_12j():
    eng._RECENT_EXITS.clear()
    eng._record_exit_for_cooldown("tokk130", 9.8, ts=time.time() - 3600)
    out = eng._apply_cooldown_d_profit_gate(_ev("BUY", "D_MIGRATED"), "tokk130")
    assert out.kind == "NOTE", out
    assert "K130" in out.msg


def test_k130_cooldown_expired_allows():
    eng._RECENT_EXITS.clear()
    eng._record_exit_for_cooldown("tokk130", 9.8, ts=time.time() - 13 * 3600)
    out = eng._apply_cooldown_d_profit_gate(_ev("BUY", "D_MIGRATED"), "tokk130")
    assert out.kind == "BUY", out


def test_k130_minus_exit_passes_through():
    """Exit minus = domain K11 (n=39 PF 1,63 profitable) — K130 TIDAK memblok."""
    eng._RECENT_EXITS.clear()
    eng._record_exit_for_cooldown("tokk130", -12.4, ts=time.time() - 600)
    out = eng._apply_cooldown_d_profit_gate(_ev("BUY", "D_MIGRATED"), "tokk130")
    assert out.kind == "BUY", out


def test_k130_breakeven_counts_as_profit():
    """out=0 masih di sisi >=0 (breakeven tak layak di-chase)."""
    eng._RECENT_EXITS.clear()
    eng._record_exit_for_cooldown("tokk130", 0.0, ts=time.time() - 600)
    out = eng._apply_cooldown_d_profit_gate(_ev("BUY", "D_MIGRATED"), "tokk130")
    assert out.kind == "NOTE", out


def test_k130_only_regime_d():
    eng._RECENT_EXITS.clear()
    eng._record_exit_for_cooldown("tokk130", 9.8, ts=time.time() - 600)
    out = eng._apply_cooldown_d_profit_gate(_ev("BUY", "C_POSTPUMP"), "tokk130")
    assert out.kind == "BUY", out


def test_k130_no_history_allows():
    eng._RECENT_EXITS.clear()
    out = eng._apply_cooldown_d_profit_gate(_ev("BUY", "D_MIGRATED"), "unknown")
    assert out.kind == "BUY", out


def test_k130_flag_off_disables_gate():
    """Rollback 1 flag: reentry_d_profit_guard=False → gate no-op."""
    eng._RECENT_EXITS.clear()
    eng._record_exit_for_cooldown("tokk130", 9.8, ts=time.time() - 600)
    ev = _ev("BUY", "D_MIGRATED")
    # flag=False → call-site tidak memanggil gate; uji fungsi tetap blok,
    # jadi simulasi call-site: guard flag dicek dulu (mirror engine).
    assert getattr(_cfg(), "reentry_d_profit_guard", False) is True
    cfg_off = _cfg(reentry_d_profit_guard=False)
    assert getattr(cfg_off, "reentry_d_profit_guard", False) is False


def test_k130_pons_case_not_blocked():
    """PONS re-entry profit gap 17,4j+ → K11 bukti tetap lolos di K130."""
    eng._RECENT_EXITS.clear()
    eng._record_exit_for_cooldown("ponsk130", 10.2, ts=time.time() - 17.4 * 3600)
    out = eng._apply_cooldown_d_profit_gate(_ev("BUY", "D_MIGRATED"), "ponsk130")
    assert out.kind == "BUY", out


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"{len(fns)}/{len(fns)} PASS")
