# -*- coding: utf-8 -*-
"""C2 — revert EVM BUKAN hop mati (temuan live: pool TasQ 0x16684607 membalas
'execution reverted' untuk slot0(); versi awal klien menandai hop GAGAL tiap
revert, sehingga 2 pool rusak -> SEMUA hop cooldown -> pump berikutnya buta).
"""
import pytest

from regime.rpc import ContractRevertError, NoHopAvailable, RpcClient

URLS = ["http://hop0.invalid/rpc", "http://hop1.invalid/rpc"]
REVERT = {"jsonrpc": "2.0", "id": 1, "error": {"code": 3, "message": "execution reverted"}}


def test_revert_angkat_contract_revert_error():
    calls = []

    def t(url, payload, timeout):
        calls.append(url)
        return REVERT

    c = RpcClient(URLS, transport=t)
    with pytest.raises(ContractRevertError):
        c.call("eth_call", [{"to": "0x" + "11" * 20, "data": "0x12345678"}, "latest"])
    assert calls == [URLS[0]]          # revert sama di semua node -> tidak diputar


def test_revert_tidak_menandai_hop_mati():
    def t(url, payload, timeout):
        if payload["method"] == "eth_call":
            return REVERT
        return {"jsonrpc": "2.0", "id": 1, "result": "0x2"}

    c = RpcClient(URLS, transport=t, fail_threshold=1)
    for _ in range(4):
        with pytest.raises(ContractRevertError):
            c.call("eth_call", [])
    assert c.call("eth_blockNumber") == "0x2"     # hop0 tetap melayani
    h = c.health()[0]
    assert h["available"] is True and h["fails"] == 0


def test_rate_limit_tetap_mematikan_hop():
    def t(url, payload, timeout):
        return {"jsonrpc": "2.0", "id": 1,
                "error": {"code": -32005, "message": "429 Too Many Requests"}}

    c = RpcClient(URLS, transport=t, fail_threshold=1)
    with pytest.raises(NoHopAvailable):
        c.call("eth_call", [])
    assert c.health()[0]["available"] is False
