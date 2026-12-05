# -*- coding: utf-8 -*-
"""K145 (04/11) — SHADOW CDIST-BLOCKED lane C: log-only, NOL gate.

Latar: gate distribusi C (bab 13 Type-2, lh>=2 latch) memblokir 97-100%
kandidat lane C. Counterfactual historis mustahil (0/105 token terblok
masih punya kline/state — survivorship). K145 mencatat tiap kandidat C
yang di-blok ke logs/regime_shadow_cdist_blocked.jsonl untuk pengukuran
forward (vonis threshold lh, OOS split-waktu setelah n>=20).

Kontrak yang diuji:
1. flag default ON (shadow_cdist_blocked_enabled=True)
2. observe_blocked menulis baris jsonl dgn field wajib
3. flag OFF → tidak menulis
4. dedupe (token, jam) — tak dobel di jam sama
5. fail-open: nilai aneh/None → tak raise, NaN → None (fail-honest)
6. NOL efek ke keputusan: blok try/except pass di strategies_v2,
   NOTE distribusi tetap dikembalikan persis seperti dulu
7. wiring strategies_v2: pemanggilan ada, dalam try/except, sebelum return NOTE
"""
import json
import sys
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime.config import RegimeConfig  # noqa: E402
from regime import shadow_cdist_blocked as scb  # noqa: E402


class _Cfg:
    def __init__(self, on=True):
        self.shadow_cdist_blocked_enabled = on


def _read(path):
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def test_k145_flag_default_on():
    c = RegimeConfig()
    assert getattr(c, "shadow_cdist_blocked_enabled", False) is True


def test_k145_writes_row(tmp_path, monkeypatch):
    monkeypatch.setattr(scb, "PATH", tmp_path / "cdist.jsonl")
    scb.reset()
    row = scb.observe_blocked(_Cfg(True), "0xabc", "TOK",
                              lower_high_count=2, retrace_pct=41.3,
                              absorb_bars=3, px=0.0012, mcap_usd=234_000.0,
                              ts=1_793_000_000.0)
    assert row is not None
    rows = _read(scb.PATH)
    assert len(rows) == 1
    r = rows[0]
    for k in ("ts", "iso", "token16", "symbol", "lower_high_count",
              "retrace_pct", "absorb_bars", "px", "mcap_usd"):
        assert k in r, f"field {k} hilang"
    assert r["lower_high_count"] == 2 and r["px"] == 0.0012


def test_k145_flag_off_no_write(tmp_path, monkeypatch):
    monkeypatch.setattr(scb, "PATH", tmp_path / "cdist2.jsonl")
    scb.reset()
    assert scb.observe_blocked(_Cfg(False), "0xdef", "T2", lower_high_count=3,
                               ts=1_793_000_000.0) is None
    assert _read(scb.PATH) == []


def test_k145_dedupe_same_hour(tmp_path, monkeypatch):
    monkeypatch.setattr(scb, "PATH", tmp_path / "cdist3.jsonl")
    scb.reset()
    ts = 1_793_000_000.0
    assert scb.observe_blocked(_Cfg(True), "0x111", "T3", 2, ts=ts) is not None
    assert scb.observe_blocked(_Cfg(True), "0x111", "T3", 2, ts=ts + 600) is None
    assert scb.observe_blocked(_Cfg(True), "0x222", "T4", 2, ts=ts + 600) is not None
    assert len(_read(scb.PATH)) == 2


def test_k145_fail_open_no_raise(tmp_path, monkeypatch):
    monkeypatch.setattr(scb, "PATH", tmp_path / "cdist4.jsonl")
    scb.reset()
    # cfg None-ish → getattr(None, ...)=False → None, tak raise
    assert scb.observe_blocked(None, "0x333", "T5", 2, ts=1_793_000_000.0) is None
    # NaN px → disimpan None (fail-honest)
    row = scb.observe_blocked(_Cfg(True), "0x444", "T6", 2, px=float("nan"),
                              ts=1_793_000_000.0)
    assert row is not None and row["px"] is None


def test_k145_wiring_strategies_v2_log_only():
    src = (ROOT / "src" / "regime" / "strategies_v2.py").read_text(encoding="utf-8")
    i0 = src.index("if self.distribution_blocked:")
    seg = src[i0:i0 + 1600]
    # shadow dipanggil SEBELUM return NOTE, dalam try/except pass
    assert "shadow_cdist_blocked" in seg
    assert "observe_blocked" in seg
    assert seg.index("observe_blocked") < seg.index("return Event")
    assert "except Exception as _e" in seg  # K145: error di-print saat debug awal
    # return NOTE distribusi tidak berubah (msg sama persis)
    assert 'msg=f"SKIP entry: distribusi terdeteksi ({self.lower_high_count} lower-highs, bab 13 Type-2)"' in seg
