# -*- coding: utf-8 -*-
"""C2 (10/10) — `regime.rpc`: block pinning (satu siklus = satu blockTag).

Kenapa penting: kalau dua pembacaan dalam satu siklus memakai block berbeda,
harga/impact bisa dihitung dari dua keadaan pool yang tidak pernah bersamaan.
Di sini dipaksa: `PinnedView` selalu memakai `hex(pin.number)`, dan hash block
diverifikasi (mismatch = reorg = fail-closed).
"""
import pytest

from regime.rpc import BlockMismatchError, RpcClient, RpcError, WrongChainError

URLS = ["http://hop0.invalid/rpc", "http://hop1.invalid/rpc"]
BLOCK = {"number": "0x50f0d0f", "hash": "0xabc123", "timestamp": "0x68f00000"}
NUM = int("0x50f0d0f", 16)
TS = int("0x68f00000", 16)


def t_block(block=BLOCK, calls=None):
    calls = calls if calls is not None else []

    def t(url, payload, timeout):
        calls.append(payload)
        if payload["method"] == "eth_getBlockByNumber":
            return {"jsonrpc": "2.0", "id": 1, "result": dict(block)}
        if payload["method"] == "eth_call":
            return {"jsonrpc": "2.0", "id": 1, "result": "0x" + "00" * 32}
        return {"jsonrpc": "2.0", "id": 1, "result": "0x1"}
    return t, calls


def test_block_pin_mengembalikan_number_hash_ts():
    t, _ = t_block()
    c = RpcClient(URLS, transport=t)
    pin = c.block_pin()
    assert pin == {"number": NUM, "hash": "0xabc123", "ts": TS}


def test_block_pin_tanpa_hash_fail_closed():
    t, _ = t_block({"number": "0x50f0d0f", "timestamp": "0x68f00000"})
    c = RpcClient(URLS, transport=t)
    with pytest.raises(RpcError) as ei:
        c.block_pin()
    assert "hash" in str(ei.value)


def test_pinned_view_memakai_satu_blocktag_untuk_semua_baca():
    t, calls = t_block()
    c = RpcClient(URLS, transport=t)
    v = c.pin()
    a = v.eth_call("0x1111111111111111111111111111111111111111", "0xaaaa")
    b = v.eth_call("0x2222222222222222222222222222222222222222", "0xbbbb")
    assert a == b == "0x" + "00" * 32
    eth_calls = [p for p in calls if p["method"] == "eth_call"]
    assert len(eth_calls) == 2
    tags = {p["params"][1] for p in eth_calls}
    assert tags == {hex(NUM)}                  # satu tag, dan bukan 'latest'
    assert "latest" not in tags


def test_pinned_view_verify_hash_cocok():
    t, _ = t_block()
    v = RpcClient(URLS, transport=t).pin()
    assert v.verify_hash() == "0xabc123"


def test_pinned_view_verify_hash_beda_fail_closed():
    calls = []

    def t(url, payload, timeout):
        calls.append(payload)
        if payload["method"] == "eth_getBlockByNumber":
            tag = payload["params"][0]
            return {"jsonrpc": "2.0", "id": 1,
                    "result": {"number": hex(NUM), "hash": "0xabc123" if tag == "latest" else "0xDEAD",
                               "timestamp": "0x1"}}
        return {"jsonrpc": "2.0", "id": 1, "result": "0x"}
    v = RpcClient(URLS, transport=t).pin()
    with pytest.raises(BlockMismatchError) as ei:
        v.verify_hash()
    assert "reorg" in str(ei.value).lower() or "hash" in str(ei.value).lower()


def test_block_hash_kosong_dari_getblock_fail_closed():
    def t(url, payload, timeout):
        if payload["method"] == "eth_getBlockByNumber":
            if payload["params"][0] == "latest":
                return {"jsonrpc": "2.0", "id": 1, "result": dict(BLOCK)}
            return {"jsonrpc": "2.0", "id": 1, "result": None}
        return {"jsonrpc": "2.0", "id": 1, "result": "0x"}
    v = RpcClient(URLS, transport=t).pin()
    with pytest.raises(BlockMismatchError):
        v.verify_hash()


def test_block_number_view_integer():
    t, _ = t_block()
    v = RpcClient(URLS, transport=t).pin()
    assert v.block_number == NUM and isinstance(v.block_number, int)
    assert v.block_tag == hex(NUM)


def test_wrong_chain_tetap_gagal_di_view():
    def t(url, payload, timeout):
        return {"jsonrpc": "2.0", "id": 1, "result": "0x1"}
    c = RpcClient(URLS, transport=t)
    with pytest.raises(WrongChainError):
        c.chain_guard()
