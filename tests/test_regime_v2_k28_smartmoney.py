# -*- coding: utf-8 -*-
"""K28 test — smart-money flow discovery (lapis-1, PDF bab B).

Desain: 1 call gmgn-cli track smartmoney per cycle; agregasi net-flow 6j;
token net-buy >= $300 dari >= 2 SM wallet & belum di universe → masuk radar
(symbol disambiguasi [SM]). Fail-open (error → [], cycle lanjut).
PDF: "jangan langsung percaya label smart money" → discovery, bukan gate.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine


def test_sm_flow_empty_on_cli_failure(monkeypatch):
    """CLI gagal → [] (fail-open, cycle tidak boleh kena dampak)."""
    import subprocess as sp

    class _R:
        returncode = 1
        stdout = ""
        stderr = "err"

    monkeypatch.setattr(sp, "run", lambda *a, **k: _R())
    assert engine._fetch_smartmoney_flow("robinhood") == []


def test_sm_flow_parses_and_filters(monkeypatch):
    """Parse: window 6j, net>=300, >=2 wallet unik; duplikat maker didedupe."""
    import subprocess as sp
    now_s = 1_800_000_000
    recs = {"list": [
        # token A: 2 SM wallet, net buy $500 → lolos
        {"timestamp": now_s - 600, "side": "buy", "amount_usd": 400.0,
         "maker": "0xaaa", "base_address": "0xTOKENA",
         "base_token": {"symbol": "AAA"}},
        {"timestamp": now_s - 300, "side": "sell", "amount_usd": 100.0,
         "maker": "0xbbb", "base_address": "0xTOKENA",
         "base_token": {"symbol": "AAA"}},
        # token B: 1 wallet saja → tolak (min_wallets=2)
        {"timestamp": now_s - 100, "side": "buy", "amount_usd": 900.0,
         "maker": "0xccc", "base_address": "0xTOKENB",
         "base_token": {"symbol": "BBB"}},
        # token C: 3 wallet, net $1000 → lolos, top
        {"timestamp": now_s - 60, "side": "buy", "amount_usd": 600.0,
         "maker": "0xddd", "base_address": "0xTOKENC",
         "base_token": {"symbol": "CCC"}},
        {"timestamp": now_s - 50, "side": "buy", "amount_usd": 300.0,
         "maker": "0xeee", "base_address": "0xTOKENC",
         "base_token": {"symbol": "CCC"}},
        {"timestamp": now_s - 40, "side": "buy", "amount_usd": 100.0,
         "maker": "0xfff", "base_address": "0xTOKENC",
         "base_token": {"symbol": "CCC"}},
        # terlalu tua (>6j) → diabaikan
        {"timestamp": now_s - 9 * 3600, "side": "buy", "amount_usd": 5000.0,
         "maker": "0x111", "base_address": "0xTOKENOLD",
         "base_token": {"symbol": "OLD"}},
    ]}

    class _R:
        returncode = 0
        stdout = json.dumps(recs)
        stderr = ""

    monkeypatch.setattr(sp, "run", lambda *a, **k: _R())
    monkeypatch.setattr(engine.time, "time", lambda: now_s + 60)
    out = engine._fetch_smartmoney_flow("robinhood")
    syms = [x["symbol"] for x in out]
    assert "CCC" in syms and "AAA" in syms, out
    assert "BBB" not in syms  # 1 wallet → tolak
    assert "OLD" not in syms  # di luar window
    c = [x for x in out if x["symbol"] == "CCC"][0]
    assert c["net_usd"] == 1000 and c["wallets"] == 3
    assert out[0]["symbol"] == "CCC"  # terurut net desc


def test_sm_flow_zero_address_ignored(monkeypatch):
    """Base address zero (native quote) diabaikan."""
    import subprocess as sp
    recs = {"list": [
        {"timestamp": 1_800_000_000 - 60, "side": "buy", "amount_usd": 900.0,
         "maker": "0xaaa",
         "base_address": "0x0000000000000000000000000000000000000000",
         "base_token": {"symbol": "ETH"}},
    ]}

    class _R:
        returncode = 0
        stdout = json.dumps(recs)
        stderr = ""

    monkeypatch.setattr(sp, "run", lambda *a, **k: _R())
    monkeypatch.setattr(engine.time, "time", lambda: 1_800_000_000)
    assert engine._fetch_smartmoney_flow("robinhood") == []
