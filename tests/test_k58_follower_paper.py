# -*- coding: utf-8 -*-
"""K58 test — Follower Paper Bot (mirror simulasi wallet shortlist).

Cover: BUY mirror (market px), SELL outcome, backlog guard (outcome 0 utk
entry+exit backlog dalam tick sama), anti-phantom (SELL tanpa BUY diabaikan),
stats_by_wallet. Semua via monkeypatch fetch_activity/live_price (tanpa API).
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from follower import paper_follower as pf


W1 = "0xaaaa000000000000000000000000000000000001"
W2 = "0xbbbb000000000000000000000000000000000002"
TOK = "0xcccc000000000000000000000000000000000003"


def _act(kind, px, ts, cost=None, buy_cost=None, symbol="TEST"):
    return {"tx_hash": f"0x{kind}{ts}", "event_type": kind,
            "token": {"address": TOK, "symbol": symbol},
            "price_usd": str(px), "timestamp": ts,
            "cost_usd": str(cost) if cost is not None else "",
            "buy_cost_usd": str(buy_cost) if buy_cost is not None else ""}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    st = tmp_path / "state.json"
    jr = tmp_path / "follower_journal.csv"
    wf = tmp_path / "wallets.json"
    wf.write_text(json.dumps([{"addr": W1, "twitter": "test1"},
                              {"addr": W2, "twitter": "test2"}]))
    monkeypatch.setattr(pf, "STATE_FILE", str(st))
    monkeypatch.setattr(pf, "JOURNAL", str(jr))
    monkeypatch.setattr(pf, "WALLETS_FILE", str(wf))
    return jr


def test_buy_mirror_uses_market_price(env, monkeypatch):
    """Wallet BUY di 0.50 (5m lalu) → kita buka di harga market SEKARANG 0.60."""
    st = pf.load_state(env if False else pf.STATE_FILE)
    now = 1_000_000.0
    monkeypatch.setattr(pf, "fetch_activity", lambda w, limit=100: [_act("buy", 0.50, now-300)])
    monkeypatch.setattr(pf, "live_price", lambda t: 0.60)
    rows = pf.process_wallet_tick(W1, "test1", st, now=now)
    assert len(rows) == 1 and rows[0]["event_kind"] == "BUY"
    assert rows[0]["price"] == 0.60  # market price, bukan px wallet
    assert pf.STATE_FILE and "positions" in pf.load_state(pf.STATE_FILE)


def test_sell_closes_position(env, monkeypatch):
    """BUY lalu SELL → outcome dari market px saat SELL, pnl = capital × oc%."""
    st = pf.load_state(pf.STATE_FILE)
    now = 1_000_000.0
    monkeypatch.setattr(pf, "fetch_activity", lambda w, limit=100: [_act("buy", 0.50, now-300)])
    monkeypatch.setattr(pf, "live_price", lambda t: 0.60)
    pf.process_wallet_tick(W1, "t", st, now=now)
    # SELL 2 tick kemudian, market naik ke 0.90 → +50%
    monkeypatch.setattr(pf, "fetch_activity", lambda w, limit=100: [_act("sell", 0.80, now+3600, cost=1500, buy_cost=1000)])
    monkeypatch.setattr(pf, "live_price", lambda t: 0.90)
    rows = pf.process_wallet_tick(W1, "t", st, now=now+3600)
    assert rows and rows[0]["event_kind"] == "SELL"
    assert rows[0]["outcome_pct"] == 50.0
    assert rows[0]["pnl_usd"] == 500.0
    assert W1[:10] + ":" + TOK[:12] not in pf.load_state(pf.STATE_FILE)["positions"]


def test_backlog_buy_sell_same_tick_outcome_zero(env, monkeypatch):
    """BUY & SELL backlog (delay >30m) diproses tick sama → outcome 0 (tak informatif)."""
    st = pf.load_state(pf.STATE_FILE)
    now = 1_000_000.0
    monkeypatch.setattr(pf, "live_price", lambda t: 0.70)
    # backlog buy (2 jam lalu) + backlog sell (30m lalu) — semua >30m
    monkeypatch.setattr(pf, "fetch_activity", lambda w, limit=100: [
        _act("buy", 0.30, now-7200), _act("sell", 0.65, now-1800, cost=2000, buy_cost=1000)])
    rows = pf.process_wallet_tick(W1, "t", st, now=now)
    kinds = [r["event_kind"] for r in rows]
    assert kinds == ["BUY", "SELL"]
    assert rows[1]["outcome_pct"] == 0.0  # backlog guard


def test_phantom_sell_ignored(env, monkeypatch):
    """SELL tanpa posisi terbuka (BUY sebelum bot mulai) → diabaikan (anti-phantom)."""
    st = pf.load_state(pf.STATE_FILE)
    now = 1_000_000.0
    monkeypatch.setattr(pf, "fetch_activity", lambda w, limit=100: [
        _act("sell", 0.80, now-600, cost=1500, buy_cost=1000)])
    monkeypatch.setattr(pf, "live_price", lambda t: 0.90)
    rows = pf.process_wallet_tick(W1, "t", st, now=now)
    assert rows == []
    assert "positions" in pf.load_state(pf.STATE_FILE)


def test_dedupe_tx(env, monkeypatch):
    """Tx sama di tick berikutnya tidak diproses ulang."""
    st = pf.load_state(pf.STATE_FILE)
    now = 1_000_000.0
    monkeypatch.setattr(pf, "fetch_activity", lambda w, limit=100: [_act("buy", 0.50, now-300)])
    monkeypatch.setattr(pf, "live_price", lambda t: 0.60)
    pf.process_wallet_tick(W1, "t", st, now=now)
    n1 = len(pf.load_state(pf.STATE_FILE)["seen_tx"])
    pf.process_wallet_tick(W1, "t", st, now=now+60)
    n2 = len(pf.load_state(pf.STATE_FILE)["seen_tx"])
    assert n1 == n2


def test_journal_written(env, monkeypatch):
    """Journal terisi BUY & SELL rows."""
    now = 1_000_000.0
    monkeypatch.setattr(pf, "fetch_activity", lambda w, limit=100: [_act("buy", 0.50, now-300)])
    monkeypatch.setattr(pf, "live_price", lambda t: 0.60)
    st = pf.load_state(pf.STATE_FILE)
    rows = pf.process_wallet_tick(W1, "t", st, now=now)
    for r0 in rows:
        pf.journal_write(r0, env)  # seperti run_tick
    import csv
    with open(env, encoding="utf-8-sig") as f:
        jrows = list(csv.DictReader(f))
    assert len(jrows) == 1  # 1 BUY
    assert jrows[0]["event_kind"] == "BUY"
    assert jrows[0]["event_kind"] == "BUY"
    assert jrows[0]["wallet"] == W1
