# -*- coding: utf-8 -*-
"""[K132 04/11] Tes shadow ladder lane B — log-only, nol gate.

Kontrak:
  * BUY B selalu lolos (shadow TIDAK memblokir — kandidat G2 belum layak)
  * shadow jsonl ditulis saat BUY dgn ratio = entry/pre_entry_peak
  * ratio < thr (0.92) = kandidat "ladder" yang akan dievaluasi forward
  * fail-open: error shadow tidak boleh mengganggu trade
"""
import io
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime.strategies_bd import MomentumStrategy  # noqa: E402
from regime.config import RegimeConfig  # noqa: E402
from regime.state import Bar4H  # noqa: E402

CFG = RegimeConfig()


def _mom_with_history(tmp_path, monkeypatch, high_history, entry_close):
    """Strategy dgn peak historis tinggi (ladder): high lama 1.10, entry di 0.98."""
    s = MomentumStrategy(CFG, "0xabc", "TST", 1000.0)
    s.regime = "B_MOMENTUM"
    # bangun peak historis: bar2 dgn high 1.10
    for i, h in enumerate(high_history):
        s.on_bar(Bar4H(i * 14400.0, h * 0.95, h, h * 0.9, h * 0.98, 0.0))
    # entry: close >= peak*0.90 (mom_close_near_peak_pct=90)
    ev = s.on_bar(Bar4H(len(high_history) * 14400.0,
                        entry_close * 0.97, entry_close * 1.01,
                        entry_close * 0.96, entry_close, 0.0))
    return s, ev


def test_b_gate_tetap_lolos_shadow_tidak_blok(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "resolve",
                        lambda self: tmp_path.joinpath("fake.py").resolve()
                        if "strategies_bd" in str(self) else Path.__orig_resolve__(self), raising=False)
    # sederhanakan: langsung pastikan BUY tetap BUY dgn peak ladder
    s = MomentumStrategy(CFG, "0xabc", "TST", 1000.0)
    s.regime = "B_MOMENTUM"
    s.on_bar(Bar4H(0.0, 1.00, 1.10, 0.95, 1.00, 0.0))   # peak -> 1.10
    ev = s.on_bar(Bar4H(14400.0, 1.05, 1.08, 1.00, 1.06, 0.0))  # close 1.06 >= 1.10*0.90=0.99
    assert ev is not None and ev.kind == "BUY"   # SHADOW TIDAK MEMBLOKIR


def test_shadow_jsonl_tertulis_saat_buy(tmp_path, monkeypatch):
    """Shadow file ditulis dgn ratio entry vs peak pra-entry."""
    shadow = tmp_path / "regime_b_ladder_shadow.jsonl"
    captured = {}

    import regime.strategies_bd as sbd

    real_open = open
    def fake_open(path, *a, **kw):
        if "regime_b_ladder_shadow" in str(path):
            captured["path"] = str(path)
            return io.open(shadow, "a", encoding="utf-8")
        return real_open(path, *a, **kw)

    monkeypatch.setattr("builtins.open", fake_open)
    s = MomentumStrategy(CFG, "0xabc", "TST", 1000.0)
    s.regime = "B_MOMENTUM"
    s.on_bar(Bar4H(0.0, 1.00, 1.10, 0.95, 1.00, 0.0))
    ev = s.on_bar(Bar4H(14400.0, 1.05, 1.08, 1.00, 1.06, 0.0))
    assert ev is not None and ev.kind == "BUY"
    assert "path" in captured, "shadow tidak ditulis saat BUY"
    rec = json.loads(io.open(shadow, encoding="utf-8").readline())
    assert rec["ratio"] is not None
    assert 0.90 <= rec["ratio"] <= 1.0   # entry dekat peak
    assert rec["pre_entry_peak"] == 1.10
    assert rec["thr"] == 0.92


def test_shadow_flag_off_tidak_nulis(tmp_path, monkeypatch):
    import regime.strategies_bd as sbd
    from dataclasses import replace
    cfg = replace(CFG, b_ladder_shadow_enabled=False)
    shadow = tmp_path / "regime_b_ladder_shadow.jsonl"
    called = {"v": False}
    real_open = open
    def fake_open(path, *a, **kw):
        if "regime_b_ladder_shadow" in str(path):
            called["v"] = True
        return real_open(path, *a, **kw)
    monkeypatch.setattr("builtins.open", fake_open)
    s = MomentumStrategy(cfg, "0xabc", "TST", 1000.0)
    s.regime = "B_MOMENTUM"
    s.on_bar(Bar4H(0.0, 1.00, 1.10, 0.95, 1.00, 0.0))
    s.on_bar(Bar4H(14400.0, 1.05, 1.08, 1.00, 1.06, 0.0))
    assert called["v"] is False and not shadow.exists()


def test_config_k132_defaults():
    assert CFG.b_vol_none_gate is True
    assert CFG.b_ladder_shadow_enabled is True
    assert CFG.b_ladder_ratio_thr == 0.92
