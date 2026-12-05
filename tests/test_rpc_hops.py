# -*- coding: utf-8 -*-
"""C2 (10/10) — `regime.rpc`: rotasi hop, health-cache, chain guard, redaksi URL.

Semua tes OFFLINE: transport disuntik (fake), tidak ada jaringan.
Dua syarat keras yang diuji di sini:
  1. URL RPC tidak boleh pernah muncul di pesan error / snapshot / log.
  2. Hop mati harus diberi cooldown (tick-loop tidak menabraknya terus),
     tapi tetap dicoba lagi setelah cooldown habis.
"""
import json

import pytest

from regime.rpc import (CHAIN_ID, HopHealth, NoHopAvailable, RpcClient, RpcError,
                        WrongChainError, load_rpc_urls)

URLS = ["http://hop0.invalid/rpc", "http://hop1.invalid/rpc", "http://hop2.invalid/rpc"]


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def fake(behavior):
    """behavior: {url: callable(payload)->dict | dict | Exception}."""
    calls = []

    def t(url, payload, timeout):
        calls.append({"url": url, "method": payload["method"], "params": payload.get("params")})
        b = behavior.get(url, OSError("unreachable"))
        if isinstance(b, Exception):
            raise b
        if callable(b):
            return b(payload)
        return b
    return t, calls


def ok(result):
    return {"jsonrpc": "2.0", "id": 1, "result": result}


def only(url, result):
    return {url: ok(result)}


# ---------- rotasi hop ----------
def test_hop0_gagal_jatuh_ke_hop1():
    t, calls = fake({URLS[0]: OSError("conn refused"), URLS[1]: ok("0x5f0d")})
    c = RpcClient(URLS, transport=t)
    assert c.call("eth_blockNumber") == "0x5f0d"
    assert [x["url"] for x in calls] == [URLS[0], URLS[1]]


def test_semua_hop_gagal_exception_bertipe_dan_tanpa_url():
    t, _ = fake({})                                   # semua unreachable
    c = RpcClient(URLS, transport=t)
    with pytest.raises(NoHopAvailable) as ei:
        c.call("eth_blockNumber")
    msg = str(ei.value)
    assert isinstance(ei.value, RpcError)
    assert "hop0" in msg and "hop2" in msg            # label hop, bukan URL
    for leak in ("http", "invalid", "/rpc"):
        assert leak not in msg


def test_balasan_error_jsonrpc_dianggap_gagal_hop_dan_redacted():
    t, calls = fake({URLS[0]: ok(None), URLS[1]: ok("0x1")})
    t0 = {URLS[0]: {"jsonrpc": "2.0", "id": 1, "error": {"code": -32005, "message": "429 quota"}},
          URLS[1]: ok("0x1")}
    t, calls = fake(t0)
    c = RpcClient(URLS, transport=t)
    assert c.call("eth_call", []) == "0x1"
    assert [x["url"] for x in calls] == [URLS[0], URLS[1]]
    # kalau SEMUA mengembalikan error -> pesan hanya berisi label hop + pesan RPC
    t2, _ = fake({u: {"jsonrpc": "2.0", "id": 1, "error": {"message": "403 Forbidden"}}
                  for u in URLS})
    c2 = RpcClient(URLS, transport=t2)
    with pytest.raises(NoHopAvailable) as ei:
        c2.call("eth_call", [])
    assert "http" not in str(ei.value) and "403 Forbidden" in str(ei.value)


def test_result_null_dianggap_kegagalan():
    t, _ = fake({URLS[0]: ok(None), URLS[1]: ok("0x2")})
    c = RpcClient(URLS, transport=t)
    assert c.call("eth_blockNumber") == "0x2"


def test_tanpa_hop_terkonfigurasi_langsung_error():
    c = RpcClient([], transport=lambda *a, **k: None)
    with pytest.raises(NoHopAvailable):
        c.call("eth_chainId")


# ---------- chain guard ----------
def test_chain_guard_4663_ok():
    t, _ = fake(only(URLS[0], "0x1237"))
    c = RpcClient(URLS, transport=t)
    assert c.chain_guard() == CHAIN_ID == 4663


def test_chain_guard_chain_lain_ditolak():
    t, _ = fake(only(URLS[0], "0x1"))
    c = RpcClient(URLS, transport=t)
    with pytest.raises(WrongChainError) as ei:
        c.chain_guard()
    assert "4663" in str(ei.value)


# ---------- health-cache ----------
def test_hop_mati_diberi_cooldown_lalu_tidak_dinabrak_terus():
    t, calls = fake({URLS[1]: ok("0x1")})              # hop0 selalu gagal
    c = RpcClient(URLS, transport=t, fail_threshold=2, cooldown_s=60.0)
    for _ in range(3):
        assert c.call("eth_blockNumber") == "0x1"
    per_hop = {}
    for x in calls:
        per_hop[x["url"]] = per_hop.get(x["url"], 0) + 1
    assert per_hop[URLS[0]] == 2                       # dicoba 2x, lalu di-skip
    assert per_hop[URLS[1]] == 3
    snap = {h["hop"]: h for h in c.health()}
    assert snap["hop0"]["available"] is False and snap["hop0"]["fails"] == 2
    assert snap["hop1"]["available"] is True


def test_hop_hidup_lagi_setelah_cooldown():
    clk = Clock(0.0)
    t, calls = fake({URLS[1]: ok("0x1")})
    c = RpcClient(URLS, transport=t, clock=clk, fail_threshold=1, cooldown_s=60.0)
    c.call("eth_blockNumber")
    assert [x["url"] for x in calls] == [URLS[0], URLS[1]]
    c.call("eth_blockNumber")
    assert [x["url"] for x in calls] == [URLS[0], URLS[1], URLS[1]]   # hop0 masih cooldown
    clk.t = 61.0
    c.call("eth_blockNumber")
    assert [x["url"] for x in calls][-2:] == [URLS[0], URLS[1]]       # hop0 dicoba lagi


def test_hop_yang_pulih_mereset_counter_gagal():
    clk = Clock(0.0)
    state = {"n": 0}

    def flaky(url, payload, timeout):
        state["n"] += 1
        if state["n"] == 1:
            raise OSError("temporary")
        return ok("0x1")
    c = RpcClient(URLS, transport=flaky, clock=clk, fail_threshold=2, cooldown_s=60.0)
    c.call("eth_blockNumber")
    assert c.health()[0]["fails"] == 1
    c.call("eth_blockNumber")
    assert c.health()[0]["fails"] == 0                 # sukses -> counter reset
    assert c.health()[0]["ok_count"] == 1


# ---------- redaksi ----------
def test_health_dan_label_tidak_memuat_url():
    t, _ = fake(only(URLS[0], "0x1"))
    c = RpcClient(URLS, transport=t)
    assert c.labels == ["hop0", "hop1", "hop2"]
    blob = json.dumps(c.health())
    for leak in ("http", "invalid", "/rpc"):
        assert leak not in blob


def test_hophealth_snapshot_bentuknya():
    h = HopHealth(3, fail_threshold=2, cooldown_s=5.0, clock=Clock(0.0))
    assert h.is_available() is True
    h.fail()
    assert h.is_available() is True and h.fails == 1
    h.fail()
    assert h.is_available() is False
    assert h.snapshot()["hop"] == "hop3"


# ---------- konfigurasi hop ----------
def test_load_rpc_urls_dari_env(monkeypatch):
    monkeypatch.setenv("RPC_4663", " a , b ,, c ")
    assert load_rpc_urls() == ["a", "b", "c"]


def test_load_rpc_urls_dari_file(tmp_path, monkeypatch):
    monkeypatch.delenv("RPC_4663", raising=False)
    p = tmp_path / ".env"
    p.write_text('RPC_4663="https://u1,https://u2"\nOTHER=1\n', encoding="utf-8")
    assert load_rpc_urls(env_file=str(p)) == ["https://u1", "https://u2"]


def test_load_rpc_urls_file_hilang_kembalikan_kosong(tmp_path, monkeypatch):
    monkeypatch.delenv("RPC_4663", raising=False)
    assert load_rpc_urls(env_file=str(tmp_path / "tidak-ada.env")) == []


def test_from_env_membangun_klien(monkeypatch):
    monkeypatch.setenv("RPC_4663", "http://h0.invalid,http://h1.invalid")
    c = RpcClient.from_env(transport=lambda *a, **k: None)
    assert c.hop_count == 2 and c.labels == ["hop0", "hop1"]
