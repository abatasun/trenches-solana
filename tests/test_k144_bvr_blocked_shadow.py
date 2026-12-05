# -*- coding: utf-8 -*-
"""K144 (04/11) — SHADOW BVR-BLOCKED lane B: log-only, NOL gate.

Latar: kajian OOS gate B vr<1,0 — counterfactual historis mustahil
(0/92 token terblok punya kline/state: survivorship; realized n=4 < 20).
K144 mencatat tiap kandidat BUY B yang di-blok B-quality ke
logs/regime_shadow_bvr_blocked.jsonl untuk pengukuran forward.

Kontrak yang diuji:
1. flag default ON (shadow_bvr_blocked_enabled=True)
2. observe_blocked menulis baris jsonl dgn field wajib
3. flag OFF → tidak menulis
4. dedupe (token, jam) — tak dobel di jam sama
5. fail-open: st aneh/None-ish → return None, tidak raise
6. NOL efek ke keputusan: engine tetap mengevolve NOTE dgn/skor flag
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime.config import RegimeConfig  # noqa: E402
from regime import shadow_bvr_blocked as svb  # noqa: E402


class _Cfg:
    def __init__(self, on=True):
        self.shadow_bvr_blocked_enabled = on


class _St:
    def __init__(self):
        self.bars_4h = [[0, 1, 2, 1, 1.5, 100.0]] * 10
        self.mcap_usd = 12_345.0


def _read(path):
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def test_k144_flag_default_on():
    c = RegimeConfig()
    assert getattr(c, "shadow_bvr_blocked_enabled", False) is True


def test_k144_writes_row(tmp_path, monkeypatch):
    monkeypatch.setattr(svb, "PATH", tmp_path / "bvr.jsonl")
    svb.reset()
    cfg, st = _Cfg(True), _St()
    row = svb.observe_blocked(cfg, st, "0xabc", "TOK", 0.72,
                              msg="SKIP entry: B quality — vol_ratio 0.72 < 1.0",
                              ev_price=0.001, ts=1_793_000_000.0)
    assert row is not None
    rows = _read(svb.PATH)
    assert len(rows) == 1
    r = rows[0]
    for k in ("ts", "iso", "token16", "symbol", "vr", "mcap_usd", "entry_px", "msg", "n_bars"):
        assert k in r, f"field {k} hilang"
    assert r["vr"] == 0.72 and r["n_bars"] == 10 and r["token16"] == "0xabc"


def test_k144_flag_off_no_write(tmp_path, monkeypatch):
    monkeypatch.setattr(svb, "PATH", tmp_path / "bvr2.jsonl")
    svb.reset()
    assert svb.observe_blocked(_Cfg(False), _St(), "0xdef", "T2", 0.5, ts=1_793_000_000.0) is None
    assert _read(svb.PATH) == []


def test_k144_dedupe_same_hour(tmp_path, monkeypatch):
    monkeypatch.setattr(svb, "PATH", tmp_path / "bvr3.jsonl")
    svb.reset()
    cfg, st, ts = _Cfg(True), _St(), 1_793_000_000.0
    assert svb.observe_blocked(cfg, st, "0x111", "T3", 0.9, ts=ts) is not None
    assert svb.observe_blocked(cfg, st, "0x111", "T3", 0.9, ts=ts + 600) is None
    assert len(_read(svb.PATH)) == 1


def test_k144_fail_open_no_raise(tmp_path, monkeypatch):
    monkeypatch.setattr(svb, "PATH", tmp_path / "bvr4.jsonl")
    svb.reset()
    # st tanpa atribut bars_4h/mcap_usd
    class _Empty:
        pass
    cfg = _Cfg(True)
    assert svb.observe_blocked(cfg, _Empty(), "0x222", "T4", None, ts=1_793_000_000.0) is not None
    # vr NaN → disimpan None (fail-honest)
    rows = _read(svb.PATH)
    assert rows[-1]["vr"] is None


def test_k144_no_gate_effect_engine_side():
    # kontrak log-only: flag TIDAK boleh muncul di jalur gate B quality (engine)
    src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
    blk = src[src.index("_apply_b_quality_gate("):src.index("market dump → pause")]
    # pemanggilan shadow harus di dalam try/except pass dan SETELAH NOTE terbentuk
    assert "shadow_bvr_blocked" in blk
    assert "observe_blocked" in blk
    # observe_blocked tidak boleh menimpa ev (nol efek)
    import re
    seg = blk[blk.index("from .shadow_bvr_blocked"):blk.index("# K11(ii)")]
    assert not re.search(r"ev\s*=\s*", seg), "K144 tidak boleh menimpa ev"


def test_k144_none_vr_fail_honest(tmp_path, monkeypatch):
    monkeypatch.setattr(svb, "PATH", tmp_path / "bvr5.jsonl")
    svb.reset()
    cfg, st = _Cfg(True), _St()
    row = svb.observe_blocked(cfg, st, "0x333", "T5", None,
                              msg="SKIP entry: B quality — vol_ratio KOSONG",
                              ts=1_793_000_000.0)
    assert row is not None and row["vr"] is None
