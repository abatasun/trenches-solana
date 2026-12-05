# -*- coding: utf-8 -*-
"""K136 (04/11) — D vol-gate T=0,8 + fail-closed None untuk entry D_MIGRATED.

Bukti: OOS split-waktu entry_ctx K99 (tools/_probe_dgate_0411.py, n=137):
- bucket vr<0,5 = racun: n=24 WR 25% PF 0,70 net -$927
- T=0,8 lolos OOS di KEDUA half: TRAIN -$551→+$260, TEST +$7.300→+$8.044
- T=1,0 GAGAL OOS (TEST -$1.896) → ambang 0,8, bukan 1,0 (ablasi K91 08/10
  konsisten; data ablasi pra-K99 = vol EXIT, bukan entry)
- vr=None post-K99: n=23 WR 22% net -$516 → fail-closed (mirror K132 RYFT)

Flag cfg.d_vol_gate DEFAULT OFF (D masih paused K129 — gate menyala hanya
bila entry D diaktifkan lagi). Rollback: d_vol_gate=False.
Mock-free: gate = pure function, diekstrak dari engine source (pola test_k90).
"""
import dataclasses
import re
import sys
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime.config import RegimeConfig  # noqa: E402
from regime import engine as eng  # noqa: E402
from regime.base import Event  # noqa: E402


def _buy(regime="D_MIGRATED"):
    return Event(kind="BUY", price=1.0, usd=1000, regime=regime, msg="t")


# ---- 1. flag & kontrak config ----
def test_k136_flag_on_with_d_unpaused():
    # [04/11 operator] entry D nyala + gate AKTIF (pasangan wajib)
    c = RegimeConfig()
    assert c.d_vol_gate is True, "K136 AKTIF (entry D dibuka, gate wajib nyala)"
    assert c.d_vol_gate_min == 0.8
    assert c.d_entry_disabled is False, "entry D harus dinyalakan bersama gate"


def test_k133_threshold_tunable():
    c = dataclasses.replace(RegimeConfig(), d_vol_gate=True, d_vol_gate_min=0.5)
    assert (c.d_vol_gate, c.d_vol_gate_min) == (True, 0.5)


# ---- 2. logika gate (pure function di engine) ----
def test_k133_disabled_passthrough():
    ev = _buy()
    assert eng._apply_d_vol_gate(ev, 0.1, enabled=False, min_vr=0.8) is ev
    assert eng._apply_d_vol_gate(ev, None, enabled=False, min_vr=0.8) is ev


def test_k133_non_d_untouched():
    for reg in ("C_POSTPUMP", "B_MOMENTUM", "A_EARLY"):
        ev = _buy(reg)
        assert eng._apply_d_vol_gate(ev, 0.1, enabled=True, min_vr=0.8) is ev


def test_k133_sell_untouched():
    ev = Event(kind="SELL", price=1.0, regime="D_MIGRATED", msg="t")
    assert eng._apply_d_vol_gate(ev, 0.1, enabled=True, min_vr=0.8) is ev


def test_k133_none_fail_closed():
    r = eng._apply_d_vol_gate(_buy(), None, enabled=True, min_vr=0.8)
    assert r.kind == "NOTE" and "K136" in r.msg and "KOSONG" in r.msg, r.msg


def test_k133_below_threshold_blocked():
    for vr in (0.0, 0.39, 0.44, 0.79):
        r = eng._apply_d_vol_gate(_buy(), vr, enabled=True, min_vr=0.8)
        assert r.kind == "NOTE" and "vol_ratio" in r.msg, (vr, r.msg)


def test_k133_at_and_above_threshold_pass():
    for vr in (0.8, 0.93, 1.0, 2.5):
        ev = _buy()
        out = eng._apply_d_vol_gate(ev, vr, enabled=True, min_vr=0.8)
        assert out is ev, vr


# ---- 3. call-site terpasang di run_forever ----
def test_k133_call_site_wired():
    src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
    assert "_apply_d_vol_gate(" in src, "call-site K136 hilang"
    m = re.search(r"gated_dv = _apply_d_vol_gate\(\s*ev,\s*ctx\.get\(\"vol_ratio\"\),"
                  r"\s*enabled=bool\(getattr\(cfg, \"d_vol_gate\", False\)\),"
                  r"\s*min_vr=float\(getattr\(cfg, \"d_vol_gate_min\", 0\.8\)\)", src)
    assert m, "wiring flag cfg d_vol_gate/d_vol_gate_min salah urutan/param"


# ---- 4. fallback getattr aman utk config lama (tanpa field baru) ----
def test_k133_engine_defaults_safe():
    src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
    # getattr default False/0.8 = perilaku lama bila cfg lama dipakai
    assert 'getattr(cfg, "d_vol_gate", False)' in src
    assert 'getattr(cfg, "d_vol_gate_min", 0.8)' in src
