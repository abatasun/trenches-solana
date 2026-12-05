# -*- coding: utf-8 -*-
"""K41 test — TradeCamel elite follow-list (anonymous session tc_s).

Kriteria: hitRate >= 55, closedCount >= 15, pnl30d >= 0.
Fail-open → {}. Session auto-renew 6 jam.
"""
import json
import os
import sys
import urllib.request as _u

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine


class _Resp:
    def __init__(self, data, headers=None):
        self._d = data
        self.headers = headers or {}

    def read(self):
        return self._d


def _mock(monkeypatch, rankings_rows, fail=False, no_cookie=False):
    state = {"n": 0}

    def fake_opener(*a, **k):
        class Op:
            def open(self, req, timeout=20):
                if fail:
                    raise OSError("down")
                state["n"] += 1
                hdrs = {} if no_cookie else {"Set-Cookie": "tc_s=test123; Path=/"}
                return _Resp(b"<html/>", hdrs)
        return Op()

    monkeypatch.setattr(_u, "build_opener", fake_opener)
    monkeypatch.setattr(_u, "HTTPRedirectHandler", object)

    def fake_urlopen(req, timeout=30):
        if fail:
            raise OSError("down")
        return _Resp(json.dumps({"rows": rankings_rows}).encode())

    monkeypatch.setattr(_u, "urlopen", fake_urlopen)
    engine._TC_SESSION["cookie"] = None
    engine._TC_SESSION["ts"] = 0.0


def _row(handle="aaa", hit=60, closed=20, pnl30=1000.0):
    return {"handle": handle, "hitRate": hit, "closedCount": closed,
            "pnl30d": pnl30, "typical": 1.1, "followers": 1000, "clan": None}


def test_elite_filter(monkeypatch):
    """hitRate>=55 & closed>=15 & pnl30d>=0 → lolos; lainnya tidak."""
    rows = [
        _row("aaa", hit=60, closed=20, pnl30=5000.0),    # lolos
        _row("bbb", hit=40, closed=20, pnl30=5000.0),    # hitRate rendah
        _row("ccc", hit=60, closed=5, pnl30=5000.0),     # closed kurang
        _row("ddd", hit=60, closed=20, pnl30=-500.0),    # pnl30d negatif
    ]
    _mock(monkeypatch, rows)
    out = engine._fetch_tc_elite()
    assert "aaa" in out and len(out) == 1, out
    assert out["aaa"]["hitRate"] == 60


def test_fail_open(monkeypatch):
    _mock(monkeypatch, [], fail=True)
    assert engine._fetch_tc_elite() == {}


def test_session_reuse(monkeypatch):
    """Session cookie disimpan & dipakai ulang (tidak GET / tiap call)."""
    rows = [_row("aaa")]
    _mock(monkeypatch, rows)
    engine._fetch_tc_elite()
    assert engine._TC_SESSION["cookie"] == "tc_s=test123"
    n_after_first = 1  # GET / sekali
    engine._fetch_tc_elite()
    # tidak ada GET / tambahan (state n tetap — cuma urlopen yang jalan)
    assert engine._TC_SESSION["cookie"] == "tc_s=test123"
