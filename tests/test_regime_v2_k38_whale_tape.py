# -*- coding: utf-8 -*-
"""K38 test — whale-tape flow discovery (robinhoodtrenches.com /api/tape).

Sumber publik tanpa key: tape buy/sell top fomo.family traders (108 wallet
terverifikasi). Kandidat: net-buy >= $50K dari >= 2 whale & sells <= 1/4 buys
dalam window 6j → masuk radar dgn suffix [W]. Fail-open (error → []).
Bukti live 04/09: MEME net +$217K (3 whale, 0 sells), FATCOIN +$50K.
"""
import json
import os
import sys
import urllib.request as _u
import time as _time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine

NOW = 1_800_000_000.0


def _rec(ts, side, usd, wallet, token="0xTOKENA", symbol="AAA"):
    return {"ts": NOW - ts, "side": side, "usd": usd, "wallet": wallet,
            "token": token, "symbol": symbol}


class _Resp:
    def __init__(self, data):
        self._d = data

    def read(self):
        return self._d


def _mock(monkeypatch, recs, fail=False):
    """Patch urllib.request.urlopen global + engine.time.time.
    (json.loads global TIDAK dipatch — data bytes → json normal.)"""
    if fail:
        def boom(req, timeout=20):
            raise OSError("network down")
        monkeypatch.setattr(_u, "urlopen", boom)
    else:
        monkeypatch.setattr(_u, "urlopen",
                            lambda req, timeout=20: _Resp(json.dumps(recs).encode()))
    monkeypatch.setattr(_time, "time", lambda: NOW + 60)


def test_whale_flow_ok_path(monkeypatch):
    recs = [
        _rec(60, "buy", 40_000, "0xw1"),
        _rec(120, "buy", 35_000, "0xw2"),   # net 75K, 2 wallet → lolos
        _rec(200, "buy", 90_000, "0xw3", token="0xTOKENB", symbol="BBB"),
        _rec(210, "sell", 89_000, "0xw3", token="0xTOKENB", symbol="BBB"),  # net 1K → tolak
        _rec(300, "buy", 80_000, "0xw4", token="0xTOKENC", symbol="CCC"),   # 1 wallet → tolak
    ]
    _mock(monkeypatch, recs)
    out = engine._fetch_whale_tape_flow()
    syms = [o["symbol"] for o in out]
    assert "AAA" in syms, out
    assert "BBB" not in syms  # net kecil
    assert "CCC" not in syms  # 1 wallet
    a = [o for o in out if o["symbol"] == "AAA"][0]
    assert a["net_usd"] == 75_000 and a["wallets"] == 2


def test_whale_flow_sells_dominate_reject(monkeypatch):
    """Sell >= 1/4 buys → ditolak (bukan akumulasi, distribusi)."""
    recs = [
        _rec(60, "buy", 100_000, "0xw1"),
        _rec(120, "sell", 40_000, "0xw1"),  # sells 40% dari buys
        _rec(180, "buy", 30_000, "0xw2"),
    ]
    _mock(monkeypatch, recs)
    out = engine._fetch_whale_tape_flow()
    assert out == [] or all(o["symbol"] != "AAA" for o in out)


def test_whale_flow_fail_open(monkeypatch):
    """Network gagal → [] (cycle tidak terganggu)."""
    _mock(monkeypatch, [], fail=True)
    assert engine._fetch_whale_tape_flow() == []


def test_whale_flow_window_filter(monkeypatch):
    """Trade di luar window 6j diabaikan."""
    recs = [_rec(9 * 3600, "buy", 500_000, "0xw1"),
            _rec(9 * 3600 + 5, "buy", 500_000, "0xw2")]
    _mock(monkeypatch, recs)
    assert engine._fetch_whale_tape_flow() == []
