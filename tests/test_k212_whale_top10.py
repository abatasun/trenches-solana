# -*- coding: utf-8 -*-
"""K212: whale top-10 delta shadow (Fase-3 plan) — flag default, PATH sandbox,
cache TTL, fail-open, nol gate."""
import json
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from regime import whale_top10 as wt  # noqa: E402
from regime.config import RegimeConfig  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture()
def sandbox(tmp_path, monkeypatch):
    p = tmp_path / "wt.jsonl"
    monkeypatch.setattr(wt, "PATH", p)
    wt.reset()
    return p


class _Sec:
    def __init__(self, top10):
        self.top10_holder_rate = top10


def _fake_gmgn(monkeypatch, nilai):
    calls = {"n": 0}

    def fake(token_full, chain="robinhood"):
        calls["n"] += 1
        return _Sec(nilai) if nilai is not None else None

    monkeypatch.setitem(sys.modules, "trenches.gmgn",
                        SimpleNamespace(gmgn_security=fake))
    return calls


def test_flag_default_true():
    assert RegimeConfig().whale_top10_enabled is True


def test_delta_turun_whale_exit(sandbox, monkeypatch):
    import time as _t
    calls = _fake_gmgn(monkeypatch, 0.30)
    cfg = RegimeConfig()
    r1 = wt.observe_top10(cfg, "0xaaa", "TOK", "B", "0xaaaa", "robinhood")
    assert r1["top10_old"] is None and r1["top10_delta"] is None  # pertama: baseline kosong
    # cache kedaluwarsa → fetch lagi, nilai turun 30% → 24%
    wt._CACHE["0xaaa"]["ts"] = _t.time() - wt.CACHE_TTL_S - 60
    _fake_gmgn(monkeypatch, 0.24)
    r2 = wt.observe_top10(cfg, "0xaaa", "TOK", "B", "0xaaaa", "robinhood",
                          open_frac=1.0, mfe_pct=8.0)
    assert r2["top10_delta"] == -6.0 and r2["whale_exit"] is True
    assert r2["accumulation"] is False and r2["top10_age_s"] == 0.0


def test_delta_naik_accumulation(sandbox, monkeypatch):
    import time as _t
    wt._CACHE["0xccc"] = {"ts": _t.time() - wt.CACHE_TTL_S - 120,
                          "top10": 0.20, "age": 120.0}
    _fake_gmgn(monkeypatch, 0.26)
    r = wt.observe_top10(RegimeConfig(), "0xccc", "TOK", "D", "0xcccc",
                         "robinhood")
    assert r["top10_delta"] == 6.0 and r["accumulation"] is True
    assert r["whale_exit"] is False


def test_fetch_gagal_jujur_kosong_dan_cache_utuh(sandbox, monkeypatch):
    import time as _t
    wt._CACHE["0xddd"] = {"ts": _t.time() - wt.CACHE_TTL_S - 30,
                          "top10": 0.30, "age": 30.0}
    _fake_gmgn(monkeypatch, None)
    r = wt.observe_top10(RegimeConfig(), "0xddd", "TOK", "B", "0xdddd",
                         "robinhood")
    assert r["top10_old"] == 0.3 and r["top10_new"] is None
    assert r["top10_delta"] is None and r["whale_exit"] is False
    # cache tidak ditimpa fetch gagal
    assert wt._CACHE["0xddd"]["top10"] == 0.30


def test_cache_tidak_fetch_ulang_dalam_ttl(sandbox, monkeypatch):
    calls = _fake_gmgn(monkeypatch, 0.33)
    cfg = RegimeConfig()
    wt.observe_top10(cfg, "0xeee", "TOK", "B", "0xeeee", "robinhood")
    r2 = wt.observe_top10(cfg, "0xeee", "TOK", "B", "0xeeee", "robinhood")
    assert calls["n"] == 1      # kedua kali: cache segar → tak fetch
    assert r2 is None           # dan tak menulis baris (anti stale-spam)
    rows = [json.loads(l) for l in
            sandbox.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1


def test_flag_false_noop(sandbox, monkeypatch):
    _fake_gmgn(monkeypatch, 0.3)
    cfg = replace(RegimeConfig(), whale_top10_enabled=False)
    assert wt.observe_top10(cfg, "0xfff", "TOK", "B", "0xffff",
                            "robinhood") is None
    assert not sandbox.exists()


def test_engine_callsite_present():
    src = (Path(__file__).resolve().parents[1] / "src" / "regime" /
           "engine.py").read_text(encoding="utf-8", errors="ignore")
    assert "from .whale_top10 import observe_top10 as _wt10" in src
    assert "_wt10(cfg, token[:16]" in src
