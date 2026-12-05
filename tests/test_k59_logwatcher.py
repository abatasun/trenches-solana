# -*- coding: utf-8 -*-
"""K59 test — L1-observasi log-watcher (mode rekam murni).

Cover: transfer-based detection (bukan CurveBuy — revisi setelah verifikasi
live: wallet top trade via pool/aggregator, CurveBuy tak memuatnya), OR-filter
topics[2] shortlist, dedupe tx, state last_block progression, journal rows.
RPC di-mock penuh (tidak ada network di test).
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from follower import logwatcher as lw


W1 = "0xaaaa000000000000000000000000000000000001"
W2 = "0xbbbb000000000000000000000000000000000002"
TOK = "0xcccc000000000000000000000000000000000003"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    st = tmp_path / "lw_state.json"
    jr = tmp_path / "logwatcher_journal.csv"
    wf = tmp_path / "wallets.json"
    wf.write_text(json.dumps([{"addr": W1, "twitter": "w1"},
                              {"addr": W2, "twitter": "w2"}]))
    monkeypatch.setattr(lw, "STATE_FILE", str(st))
    monkeypatch.setattr(lw, "JOURNAL", str(jr))
    monkeypatch.setattr(lw, "WALLETS_FILE", str(wf))
    return jr


def _log(tx_suffix, to_wallet, blk=100, qty_eth=1.5):
    """Simulasi SWAP log router pons — wallet ada di DATA (K59c)."""
    return {
        "address": "0x65050a9b7e507500000000000000000000000000",
        "topics": [lw.TOPIC_SWAP_ROUTER,
                   "0x" + "0" * 64,
                   "0x" + "0" * 64],
        "data": "0x" + to_wallet[2:] + "0" * 40 + hex(int(qty_eth * 1e18))[2:].rjust(64, "0"),
        "blockNumber": hex(blk), "transactionHash": f"0x{tx_suffix}" + "0" * 60,
    }


def test_scan_detects_shortlist_transfer(env, monkeypatch):
    """Transfer ke wallet W1 (shortlist) → terdeteksi & dijurnal."""
    st = lw.load_state(env)
    logs = [_log("a1", W1, blk=100, qty_eth=2.0)]
    monkeypatch.setattr(lw, "_rpc", lambda m, p, timeout=15: (
        hex(110) if m == "eth_blockNumber" else
        ({"timestamp": hex(1_000_000_000)} if m == "eth_getBlockByNumber" else logs)))
    rows = lw.scan_tick(lw.load_wallets(), st, journal_path=env, now=1_000_001_000)
    assert len(rows) == 1
    assert rows[0]["wallet"].lower() == W1.lower()
    assert rows[0]["event"] == "SWAP"
    assert rows[0]["detect_delay_s"] == 1000.0
    assert rows[0]["wallet_tag"] == "w1"
    # journal written
    import csv
    with open(env, encoding="utf-8-sig") as f:
        jrows = list(csv.DictReader(f))
    assert len(jrows) == 1
    assert jrows[0]["wallet"].lower() == W1.lower()


def test_scan_ignores_non_shortlist(env, monkeypatch):
    """Transfer ke wallet lain (bukan shortlist) → tidak dijurnal."""
    st = lw.load_state(env)
    other = "0xdddd000000000000000000000000000000000004"
    logs = [_log("b1", other, blk=100)]
    monkeypatch.setattr(lw, "_rpc", lambda m, p, timeout=15: (
        hex(110) if m == "eth_blockNumber" else
        ({"timestamp": hex(1_000_000_000)} if m == "eth_getBlockByNumber" else logs)))
    rows = lw.scan_tick(lw.load_wallets(), st, journal_path=env, now=1_000_001_000)
    assert rows == []


def test_state_block_progression(env, monkeypatch):
    """last_block maju ke latest setelah tick → tidak re-scan block lama."""
    st = lw.load_state(env)
    monkeypatch.setattr(lw, "_rpc", lambda m, p, timeout=15: (
        hex(110) if m == "eth_blockNumber" else
        ({"timestamp": hex(1_000_000_000)} if m == "eth_getBlockByNumber" else
         [_log("c1", W1, blk=105)])))
    lw.scan_tick(lw.load_wallets(), st, journal_path=env, now=1_000_001_000)
    assert st["last_block"] == 110
    # tick kedua: log di block lama tidak diproses ulang
    rows2 = lw.scan_tick(lw.load_wallets(), st, journal_path=env, now=1_000_002_000)
    assert rows2 == []


def test_dedupe_tx(env, monkeypatch):
    """Tx sama muncul 2x (overlap window) → hanya sekali."""
    st = lw.load_state(env)
    calls = {"n": 0}
    def fake_rpc(m, p, timeout=15):
        if m == "eth_blockNumber":
            calls["n"] += 1
            return hex(110 + calls["n"] * 5)  # block maju tiap tick
        if m == "eth_getBlockByNumber":
            return {"timestamp": hex(1_000_000_000)}
        return [_log("d1", W1, blk=100)]
    monkeypatch.setattr(lw, "_rpc", fake_rpc)
    lw.scan_tick(lw.load_wallets(), st, journal_path=env, now=1_000_001_000)
    rows2 = lw.scan_tick(lw.load_wallets(), st, journal_path=env, now=1_000_002_000)
    assert rows2 == []  # tx sama → dedupe
