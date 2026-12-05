# -*- coding: utf-8 -*-
"""K43b test — persist flag _unit_mismatch di fetch_token_state (bug overwrite).

Bug live (08/09, RKST BUY @ $149.71 masuk journal): K43 (cd0a3a5) set
`st._unit_mismatch = True` di line ratio-check, TAPI line warisan K29
`st._unit_mismatch = bool(_unit_mismatch)` MENIMPA balik dgn False utk kasus
token=BASE (RKST). Guard K43 tidak pernah persist → BUY poison lolos.

Fix: merge `st._unit_mismatch = bool(_unit_mismatch) or _ratio_bad`.

Test ini INTEGRASI: monkeypatch _gecko_json/_fetch_holders/_fetch_gmgn_info,
panggil fetch_token_state sungguhan (bukan helper murni seperti test K43 lama
yang tidak men-cover persist flag).
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.base import Event
from regime.config import RegimeConfig

RKST = "0x" + "8d1612b4b78ebf08cfbf01a04fa270ccbb0509a2"
SPCX = "0x" + "1111111111111111111111111111111111111111"
POOL = "0x" + "2222222222222222222222222222222222222222"


def _pool_payload(px_base, rel_base, rel_quote, px_quote=None):
    attrs = {
        "base_token_price_usd": str(px_base),
        "fdv_usd": "1000000",
        "reserve_in_usd": "50000",
        "pool_created_at": "2026-09-01T00:00:00Z",
    }
    if px_quote is not None:
        attrs["quote_token_price_usd"] = str(px_quote)
    rels = {
        "base_token": {"data": {"id": rel_base}},
        "quote_token": {"data": {"id": rel_quote}},
    }
    return {"data": {"attributes": attrs, "relationships": rels}}


def _fake_gecko(map_fn):
    return map_fn


@pytest.fixture()
def patch_engine(monkeypatch):
    monkeypatch.setattr(engine, "_fetch_holders", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_fetch_gmgn_info", lambda *a, **k: {})
    return monkeypatch


def _setup_gecko(monkeypatch, pool_payload, ohlcv):
    """ohlcv: list [ts, o, h, l, c, vol] (close = index 4)."""

    def fake_gecko(url):
        if "/ohlcv/" in url:
            return {"data": {"attributes": {"ohlcv_list": ohlcv}}}
        if "/tokens/" in url:
            return {"data": {"attributes": {"symbol": "TEST"}}}
        return pool_payload

    monkeypatch.setattr(engine, "_gecko_json", fake_gecko)


def test_k43b_ratio_mismatch_persists_rkst_case(patch_engine):
    """RKST: token=BASE, px live $0.0077, bars close $153 → flag PERSIST (bug lama: False)."""
    cfg = RegimeConfig()
    _setup_gecko(patch_engine, _pool_payload(0.0077, f"robinhood_{RKST}", f"robinhood_{SPCX}"),
                 [[1788700000, 150.0, 155.0, 149.0, 153.0, 1000]])
    st = engine.fetch_token_state(cfg, RKST, "RKST", POOL, None)
    assert st is not None
    assert st._unit_mismatch is True, "K43b: ratio-check harus persist (dulu ditimpa K29 line)"


def test_k43b_low_ratio_also_flags(patch_engine):
    """Arah sebaliknya: bars $0.001 vs live px $1 (ratio < 0.02) → flag juga."""
    cfg = RegimeConfig()
    _setup_gecko(patch_engine, _pool_payload(1.0, f"robinhood_{RKST}", f"robinhood_{SPCX}"),
                 [[1788700000, 0.001, 0.0012, 0.0009, 0.001, 1000]])
    st = engine.fetch_token_state(cfg, RKST, "RKST", POOL, None)
    assert st is not None
    assert st._unit_mismatch is True


def test_k43b_healthy_not_flagged(patch_engine):
    """Token sehat: bar close ≈ live px → TIDAK flagged (jangan false-positive)."""
    cfg = RegimeConfig()
    _setup_gecko(patch_engine, _pool_payload(0.41, f"robinhood_{RKST}", f"robinhood_{SPCX}"),
                 [[1788700000, 0.40, 0.42, 0.39, 0.415, 1000]])
    st = engine.fetch_token_state(cfg, RKST, "RKST", POOL, None)
    assert st is not None
    assert st._unit_mismatch is False


def test_k43b_token_as_quote_still_flagged(patch_engine):
    """K29 path tidak rusak: token=QUOTE → flag tetap True (via jalur _unit_mismatch)."""
    cfg = RegimeConfig()
    # token di-track = QUOTE (RABBIT), base = WYFI; bars = harga WYFI ≈ px quote → ratio sehat
    _setup_gecko(patch_engine, _pool_payload(17.84, f"robinhood_{SPCX}", f"robinhood_{RKST}",
                                             px_quote=17.84),
                 [[1788700000, 17.8, 17.9, 17.7, 17.84, 1000]])
    st = engine.fetch_token_state(cfg, RKST, "RABBIT", POOL, None)
    assert st is not None
    assert st._unit_mismatch is True


def test_k43b_end_to_end_buy_blocked(patch_engine):
    """End-to-end kasus live: fetch → flag → BUY diblok _apply_live_dev_gate (NOTE)."""
    cfg = RegimeConfig()
    _setup_gecko(patch_engine, _pool_payload(0.0077, f"robinhood_{RKST}", f"robinhood_{SPCX}"),
                 [[1788700000, 150.0, 155.0, 149.0, 153.0, 1000]])
    st = engine.fetch_token_state(cfg, RKST, "RKST", POOL, None)
    ev = Event(kind="BUY", price=153.0, regime="B_MOMENTUM", msg="t")
    out = engine._apply_live_dev_gate(ev, st)
    assert out.kind == "NOTE", out
    assert "unit mismatch" in out.msg
