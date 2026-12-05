# -*- coding: utf-8 -*-
"""BVR-STRATA (10/11): lapis bs_h1 x vr pada report blocked — log-only, deterministik."""
import json, sys
from pathlib import Path
import pytest

ROOT = Path(r"D:/bots/trenches-playbook-bot")
TOOLS = str(ROOT / "tools")

@pytest.fixture()
def mod(tmp_path, monkeypatch):
    if TOOLS not in sys.path:
        sys.path.insert(0, TOOLS)
    import shadow_blocked_report as m
    monkeypatch.setattr(m, "LOGS", tmp_path)
    monkeypatch.setattr(m, "STATE_DIR", tmp_path / "regime_state")
    monkeypatch.setattr(m, "JOURNAL", tmp_path / "regime_journal.csv")
    monkeypatch.setattr(m, "SOURCES", [
        ("cdist", tmp_path / "regime_shadow_cdist_blocked.jsonl", "px"),
        ("mkt", tmp_path / "regime_shadow_mkt_blocked.jsonl", "entry_px"),
        ("bvr", tmp_path / "regime_shadow_bvr_blocked.jsonl", "entry_px"),
    ])
    m.reset_resolve_cache()
    return m

ADDR = "0x" + "ab" * 20

def _state(tmp_path, addr, bars):
    p = tmp_path / "regime_state" / f"{addr}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"token": addr, "bars_4h": bars}), encoding="utf-8")

def test_strata_lapis_dan_vonis(mod, tmp_path):
    # 2 token: BUY-dom vr>=0.75 (turun) & SELL-dom vr<0.75 (naik)
    _state(tmp_path, ADDR, [[0.0, 1, 1, 1, 1.0, 10.0], [48 * 3600.0, 1, 1, 0.9, 0.9, 10.0]])
    other = "0x" + "cd" * 20
    _state(tmp_path, other, [[0.0, 1, 1, 1, 1.0, 10.0], [48 * 3600.0, 1, 1, 1.2, 1.2, 10.0]])
    _write = tmp_path / "regime_shadow_bvr_blocked.jsonl"
    rows = [
        {"ts": 0.0, "token16": ADDR, "symbol": "ABUY", "entry_px": 1.0, "bs_h1": 2.0, "vr": 0.8},
        {"ts": 0.0, "token16": other, "symbol": "CSELL", "entry_px": 1.0, "bs_h1": 0.5, "vr": 0.4},
    ]
    _write.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    txt = mod.report(horizons_h=(24.0,), lot_usd=100.0)
    assert "STRATA (bs_h1 × vr, log-only):" in txt
    assert "BUY-dom|vr>=0.75" in txt and "SELL-dom|vr<0.75" in txt
    # BUY-dom vr>=0.75: 0.9/1-1 = -10% -> gate benar
    # SELL-dom vr<0.75: 1.2/1-1 = +20% -> gate melewatkan profit
    assert "gate benar" in txt and "gate melewatkan profit" in txt

def test_strata_skip_tanpa_snapshot(mod, tmp_path):
    # row tanpa bs_h1 (pra-K149) -> tidak masuk strata, tidak crash
    _write = tmp_path / "regime_shadow_bvr_blocked.jsonl"
    _write.write_text(json.dumps({"ts": 0.0, "token16": ADDR, "symbol": "X", "entry_px": 1.0}) + "\n", encoding="utf-8")
    txt = mod.report(horizons_h=(24.0,), lot_usd=100.0)
    assert "STRATA" not in txt

def test_strata_row_lama_tanpa_snapshot_tetap_lapor(mod, tmp_path):
    # campuran: 1 row dgn snapshot + 1 tanpa -> hanya yg ber-snapshot dilapis
    _state(tmp_path, ADDR, [[0.0, 1, 1, 1, 1.0, 10.0], [48 * 3600.0, 1, 1, 1.5, 1.5, 10.0]])
    _write = tmp_path / "regime_shadow_bvr_blocked.jsonl"
    rows = [
        {"ts": 0.0, "token16": ADDR, "symbol": "NEW", "entry_px": 1.0, "bs_h1": 1.5, "vr": 0.9},
        {"ts": 1.0, "token16": ADDR, "symbol": "OLD", "entry_px": 1.0},
    ]
    _write.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    txt = mod.report(horizons_h=(24.0,), lot_usd=100.0)
    assert "STRATA (bs_h1 × vr, log-only):" in txt
    assert "BUY-dom|vr>=0.75" in txt and "n=  1" in txt  # hanya row ber-snapshot
