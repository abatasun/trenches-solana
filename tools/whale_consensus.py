# -*- coding: utf-8 -*-
"""K63c-v3 — CONSENSUS WHALE-TOKEN MATRIX (konsep user):
1. TREK whale (wallet shortlist + whale besar yang terverifikasi)
2. TRACK semua token yang mereka akumulasi
3. GABUNGKAN: token mana yang paling banyak diakumulasi oleh whale berbeda
   = CONSENSUS RANKING (distinct whale count per token)

Sumber: transfer logs per whale (7 hari) → agregasi token → ranking.
Bukan ukuran dana — ukuran JUMLAH WHALE YANG SETUJU.
"""
import os
import sys
import json
import time
import collections
import urllib.request

# ROOT = repo tempat script ini berada (dulu hardcode ke repo basi empty-window)
_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("TRENCHES_ROOT") or os.path.dirname(_HERE)
_SRC = None
for _cand in (os.path.join(ROOT, "src"),
              r"D:/bots/trenches-playbook-bot/src"):
    if os.path.isdir(_cand):
        sys.path.insert(0, _cand)
        _SRC = _cand
        break
from follower import logwatcher as lw

TRANSFER = lw.TOPIC_TRANSFER
STATE = os.path.join(ROOT, "data", "whale_track_state.json")
DAYS = 7
CHUNK = 20000

# Whale targets: shortlist 8 + whale terverifikasi dari scan
WHALES = {
    # shortlist 8
    "0xbf004bff64725914ee36d03b87d6965b0ced4903": "aa_AFeng",
    "0xeeefff8ce2710fa490e0fcb794235e873c252d2e": "shenron__1",
    "0x371903abb32f5f69b536b77495e92adedfea25da": "yodacalls",
    "0x6f37d369d16ff7b235cfc787ae3f59ebbad0f4d3": "imtheline",
    "0x573f037c582c5c93f5e19c85bd2e75db04d3ab84": "scan4-fido",
    "0x66eb8af30805daa21be28e08f13b0a8fe0aa2f1a": "scan4-if",
    "0xf1d97e5774694a2a9c8759d1e40e8b1c50a1f5f9": "scan4-asi",
    "0x61fd0d043d519f5a2bd05785000f30db96809429": "scan4-asteroid",
    # whale besar terverifikasi
    "0x9eb42f017e793512e4734f8785de605c4cb3a24e": "onchainzera (8.4 ETH)",
    "0xdd9cdddb4a96a0e66d18e4860ca7195ab8d7c7bc": "EOA whale (3.2 ETH)",
    "0x6617930979a44f0d97ee79e13e29ae22c0a27e0b": "CASHCAT whale ($420K)",
}

KNOWN_SYMBOLS = {
    "0xe2324ff2a59f8ecba8c321c6466e59121c00e795": "CME",
}

def fp(s):
    print(s, flush=True)

def token_symbol(addr, cache):
    if addr in KNOWN_SYMBOLS:
        return KNOWN_SYMBOLS[addr]
    if addr in cache:
        return cache[addr]
    try:
        url = f"https://api.dexscreener.com/latest/dex/tokens/{addr}"
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
        dd = json.loads(urllib.request.urlopen(req, timeout=8).read())
        pairs = dd.get("pairs") or []
        if pairs:
            sym = pairs[0]["baseToken"].get("symbol", addr[:10])
            px = float(pairs[0]["priceUsd"])
            chg = pairs[0].get("priceChange", {}).get("h24", "?")
            cache[addr] = f"{sym}"
            return sym
    except Exception:
        pass
    cache[addr] = addr[:10]
    return addr[:10]

def whale_token_flow(whale, latest):
    """Semua token yang masuk ke whale 7 hari → {token: {qty_in, n, last_blk}}."""
    flow = collections.defaultdict(lambda: {"in": 0.0, "n": 0, "last": 0})
    start = latest - DAYS * 43200
    while start < latest:
        end = min(start + CHUNK, latest)
        try:
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_getLogs",
                "params": [{"fromBlock": hex(start), "toBlock": hex(end),
                            "topics": [TRANSFER, None, "0x" + "0"*24 + whale[2:]]}]})
            d = json.loads(urllib.request.urlopen(urllib.request.Request(
                lw.RPC, data=body.encode(),
                headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}),
                timeout=60).read())
            for lg in (d.get("result") or []):
                c = lg["address"]
                try:
                    qty = int(lg["data"][2:66], 16) / 1e18
                except Exception:
                    qty = 0
                f = flow[c]
                f["in"] += qty
                f["n"] += 1
                f["last"] = max(f["last"], int(lg["blockNumber"], 16))
        except Exception as e:
            fp(f"  chunk err {str(e)[:40]}")
        start = end
        time.sleep(0.7)
    return flow

if __name__ == "__main__":
    latest = int(lw._rpc("eth_blockNumber", []), 16)
    fp(f"=== WHALE→TOKEN CONSENSUS MATRIX (7 hari, {len(WHALES)} whale) ===")
    # STEP 1: trek tiap whale → token apa saja yang dia akumulasi
    token_whales = collections.defaultdict(list)  # token → [(whale, qty)]
    cache = {}
    for whale, tag in WHALES.items():
        flow = whale_token_flow(whale, latest)
        fp(f"\n{tag} ({whale[:14]}):")
        # filter: token dgn >=2 transfer (aktivitas nyata) & qty signifikan
        bought = [(c, f) for c, f in flow.items() if f["n"] >= 2 and f["in"] > 0]
        for c, f in sorted(bought, key=lambda x: -x[1]["in"])[:5]:
            sym = token_symbol(c, cache)
            fp(f"   {sym[:16]:<16} qty={f['in']:>16,.2f} (x{f['n']} transfer)")
            token_whales[c].append((whale, tag, f["in"]))
        time.sleep(0.6)
    # STEP 2: konsensus — token yang diakumulasi WHALE TERBANYAK (distinct)
    fp(f"\n{'='*70}")
    fp("=== CONSENSUS RANKING: TOKEN PALING BANYAK DIAKUMULASI WHALE ===")
    ranked = sorted(token_whales.items(), key=lambda x: -len(x[1]))
    fp(f"{'#':<3} {'token':<16} {'whale count':>11} {'whales':<40}")
    for i, (tok, wl) in enumerate(ranked[:12], 1):
        sym = token_symbol(tok, cache)
        names = ", ".join(t for _, t, _ in wl)[:38]
        total_qty = sum(q for _, _, q in wl)
        fp(f"{i:<3} {sym[:14]:<16} {len(wl):>11} {names:<40} qty={total_qty:,.0f}")
    json.dump({"token_whales": {t: [(w, tag, q) for w, tag, q in wl]
                                 for t, wl in token_whales.items()},
               "ts": time.time()},
              open(STATE, "w"), indent=1)
    fp(f"\nstate saved: {STATE}")
