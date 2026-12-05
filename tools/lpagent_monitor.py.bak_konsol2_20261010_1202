# -*- coding: utf-8 -*-
"""K61 — LP Agent Monitor: pantau posisi Uniswap V4 wallet lpagent (custodial).

Sumber data: blockchain RH chain langsung (API lpagent tertutup 403).
Yang dipantau per posisi: NFT masuk/keluar PM V4, fee klaim (token transfer),
harga live pair via DexScreener → status in/out-of-range approximation.
"""
import sys
import json
import time
import collections
import datetime
import urllib.request

sys.path.insert(0, r"C:/Users/akunp/.cursor/projects/empty-window/trenches-playbook-bot/src")
from follower import logwatcher as lw

WALLET = "0xcce921455f07b3c655d75b2db4a5a681ecbab1b2"
PM_V4 = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"  # Uniswap V4 PositionManager RH
TRANSFER = lw.TOPIC_TRANSFER
USDG = "0x6627bb221e6d"  # prefix USDG (full dari log sebelumnya jika ada)


def dex_price(symbol: str):
    try:
        url = f"https://api.dexscreener.com/latest/dex/search?q={symbol}%20USDG"
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
        dd = json.loads(urllib.request.urlopen(req, timeout=10).read())
        rh = [p for p in (dd.get("pairs") or []) if p.get("chainId") == "robinhood"]
        if rh:
            p = rh[0]
            return {"px": float(p["priceUsd"]),
                    "chg24": p.get("priceChange", {}).get("h24"),
                    "liq": float((p.get("liquidity") or {}).get("usd") or 0),
                    "vol24": float((p.get("volume") or {}).get("h24") or 0)}
    except Exception:
        pass
    return None


def block_time(blk_hex: str) -> str:
    try:
        bd = lw._rpc("eth_getBlockByNumber", [blk_hex, False])
        return datetime.datetime.fromtimestamp(int(bd["timestamp"], 16)).strftime("%d/%m %H:%M")
    except Exception:
        return "?"


def scan(days: int = 10) -> dict:
    latest = int(lw._rpc("eth_blockNumber", []), 16)
    t1 = "0x" + "0" * 24 + WALLET[2:]
    nft_in, nft_out, fee_in = [], [], []
    CH = 20000
    start_block = latest - days * 43200
    start = start_block
    while start < latest:
        end = min(start + CH, latest)
        try:
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_getLogs",
                "params": [{"fromBlock": hex(start), "toBlock": hex(end),
                            "address": PM_V4, "topics": [TRANSFER]}]})
            d = json.loads(urllib.request.urlopen(urllib.request.Request(
                lw.RPC, data=body.encode(),
                headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}), timeout=60).read())
            for lg in (d.get("result") or []):
                ts = lg.get("topics") or []
                if len(ts) < 3:
                    continue
                blk = int(lg["blockNumber"], 16)
                if ts[2].endswith(WALLET[2:].lower()):
                    nft_in.append({"blk": blk, "from": ts[1][-8:]})
                elif ts[1].endswith(WALLET[2:].lower()):
                    nft_out.append({"blk": blk, "to": ts[2][-8:]})
        except Exception as e:
            print(f"chunk {start}: {str(e)[:60]}")
        start = end
        time.sleep(0.7)
    return {"nft_in": nft_in, "nft_out": nft_out}


if __name__ == "__main__":
    print(f"=== LP AGENT MONITOR — wallet {WALLET[:14]} ===")
    r = scan(10)
    print(f"\nPosisi V4 baru (NFT in): {len(r['nft_in'])}")
    for e in r["nft_in"]:
        print(f"  {block_time(hex(e['blk']))} blk={e['blk']} from={e['from']}")
    print(f"\nPosisi keluar/burn (NFT out): {len(r['nft_out'])}")
    for e in r["nft_out"]:
        print(f"  {block_time(hex(e['blk']))} blk={e['blk']} to={e['to']}")
    # live harga pair yang terlihat di screenshot
    print("\n=== HARGA LIVE PAIR ===")
    for sym in ["JACOB", "URMOM"]:
        p = dex_price(sym)
        if p:
            print(f"  {sym}/USDG: ${p['px']:.8g} Δ24h={p['chg24']}% liq=${p['liq']:,.0f} vol24=${p['vol24']:,.0f}")
