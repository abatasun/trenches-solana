# -*- coding: utf-8 -*-
"""K210: exit-context snapshot log-only — flag default, PATH sandbox (bukan
produksi, lesson K204), fail-open, nol efek keputusan."""
import json
from dataclasses import replace

from regime import exit_context as xc
from regime.config import RegimeConfig

import pytest


@pytest.fixture()
def sandbox(tmp_path, monkeypatch):
    p = tmp_path / "xc.jsonl"
    monkeypatch.setattr(xc, "PATH", p)
    return p


class _Pos:
    price = 0.01
    entry_usd = 100.0
    bars = 3
    mfe_pct = 12.5


class _St:
    bars_4h = [(1.0, 2, 3, 4, 0.0090, 100.0),
               (2.0, 2, 3, 4, 0.0095, 110.0),
               (3.0, 2, 3, 4, 0.0101, 120.0)]
    mcap_usd = 900_000.0
    liquidity_usd = 40_000.0
    holders_history = [10, 11, 12, 14]


def test_flag_default_true():
    assert RegimeConfig().exit_context_enabled is True


def test_observe_open_writes_row(sandbox):
    xc.observe_open(RegimeConfig(), _St(), _Pos(), "0xabc", "TOK",
                    "B_MOMENTUM", vol_ratio=1.2, lower_highs=0)
    rows = [json.loads(l) for l in
            sandbox.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1
    r = rows[0]
    assert r["event"] == "open" and r["token16"] == "0xabc"
    assert r["mfe_pct"] == 12.5 and r["vol_ratio"] == 1.2
    assert r["holders_delta3"] == 3.0  # hh[-1]-hh[-3] = 14-11 (sama dgn ctx engine)
    assert r["bar_age_min"] is not None
    assert r["up2"] is True  # dua close naik berturut


def test_flag_false_noop(sandbox):
    cfg = replace(RegimeConfig(), exit_context_enabled=False)
    xc.observe_open(cfg, _St(), _Pos(), "0xabc", "TOK", "B_MOMENTUM")
    assert not sandbox.exists()


def test_pos_none_noop(sandbox):
    xc.observe_open(RegimeConfig(), _St(), None, "0xabc", "TOK", "D")
    assert not sandbox.exists()


def test_fail_open_junk_state(sandbox):
    st = _St()
    st.holders_history = ["x", None]  # junk → field None, tanpa raise
    xc.observe_open(RegimeConfig(), st, _Pos(), "0xabc", "TOK", "D")
    rows = [json.loads(l) for l in
            sandbox.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["holders"] is None
    assert rows[0]["holders_delta3"] is None


def test_engine_callsite_present():
    """Call-site K210 ada di engine (anti pola K159c: wiring lupa dipasang)."""
    from pathlib import Path
    eng = Path(__file__).resolve().parents[1] / "src" / "regime" / "engine.py"
    src = eng.read_text(encoding="utf-8", errors="ignore")
    assert "from .exit_context import observe_open as _xc_open" in src
    assert "_xc_open(cfg, st," in src  # flag dicek di module, bukan call-site
