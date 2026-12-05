# -*- coding: utf-8 -*-
"""K59 — L1-observasi Log-Watcher (mode rekam murni, TANPA eksekusi).

Mengukur kurva edge-decay: seberapa cepat & seberapa besar harga bergerak
setelah CurveBuy wallet shortlist — data untuk memutuskan apakah L1 penuh
(150ms + eksekusi) layak dibangun.

Mekanik:
- Polling eth_getLogs (topic CurveBuy ASLI dari Loxley chain.js) interval
  POLL_S detik, filter topics[1] = wallet shortlist.
- Tiap event baru: catat block_time vs detection_time (delay deteksi nyata)
  + harga market saat deteksi vs harga implier CurveBuy (quoteIn/tokensOut).
- Journal: logs/logwatcher_journal.csv (append, dedupe tx).

TANPA: eksekusi, private key, simulasi posisi. Murni observasi.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone

import urllib.request

ROOT = (r"C:\Users\akunp\.cursor\projects\empty-window\trenches-playbook-bot")
RPC = "https://rpc.mainnet.chain.robinhood.com"
WALLETS_FILE = os.path.join(ROOT, "data", "follow_wallets.json")
JOURNAL = os.path.join(ROOT, "logs", "logwatcher_journal.csv")
STATE_FILE = os.path.join(ROOT, "data", "logwatcher_state.json")

# K59c REVISI FINAL: RPC RH getLogs + topics[2]-wallet filter TIDAK RELIABLE
# (verifikasi 09/09: tx nyata aa_AFeng ada di log, tapi getLogs topics[2]=wallet
# return 0; OR-10 kadang 3 kadang 0). SOLUSI: ambil SWAP event router pons
# (0x205442d6, tanpa filter wallet) → filter wallet dari DATA log di Python.
# Referensi topic: Loxley cli/chain.js + receipt tx nyata.
TOPIC_SWAP_ROUTER = "0x205442d60b70af1203d43cab62352c3b69b94f091be32fe683198057282b5c92"
TOPIC_TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"  # legacy ref
TOPIC_BUY = TOPIC_SWAP_ROUTER
TOPIC_SELL = TOPIC_SWAP_ROUTER

POLL_S = 8          # detik antar polling (aman RPC publik; ~10.8K req/hari)
BLOCK_RANGE = 400   # block per query (RH block ~2s → ~13 menit window, overlap aman)


def _rpc(method: str, params: list, timeout: int = 15):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    req = urllib.request.Request(RPC, data=body.encode(),
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "Mozilla/5.0 (regime-logwatcher)"})
    d = json.loads(urllib.request.urlopen(req, timeout=timeout).read())
    if "error" in d:
        raise RuntimeError(str(d["error"]))
    return d["result"]


def latest_block() -> int:
    return int(_rpc("eth_blockNumber", []), 16)


def load_wallets(path: str | None = None) -> dict[str, str]:
    """addr(lower) → twitter tag. path None → WALLETS_FILE runtime."""
    path = path or WALLETS_FILE
    with open(path, encoding="utf-8") as f:
        wl = json.load(f)
    return {w["addr"].lower(): (w.get("twitter") or "anon") for w in wl}


def load_state(path: str = STATE_FILE) -> dict:
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {"last_block": None, "seen_tx": []}


def save_state(st: dict, path: str = STATE_FILE) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    st["seen_tx"] = st.get("seen_tx", [])[-2000:]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(st, f)


def _journal_init(path: str = JOURNAL) -> None:
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        import csv
        with open(path, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(
                ["ts_detected", "wallet", "wallet_tag", "event", "curve", "tx",
                 "block", "block_time", "detect_delay_s", "wallet_px",
                 "market_px_at_detect", "px_drift_pct", "quote_eth"])


def journal_write(row: dict, path: str = JOURNAL) -> None:
    import csv
    _journal_init(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([
            f"{row['ts_detected']:.0f}", row["wallet"], row["wallet_tag"],
            row["event"], row["curve"], row["tx"], row["block"],
            f"{row['block_time']:.0f}", f"{row['detect_delay_s']:.0f}",
            f"{row['wallet_px']:.10f}" if row.get("wallet_px") else "",
            f"{row['market_px_at_detect']:.10f}" if row.get("market_px_at_detect") else "",
            f"{row['px_drift_pct']:.2f}" if row.get("px_drift_pct") is not None else "",
            f"{row.get('quote_eth', ''):.6f}" if row.get("quote_eth") else ""])


def scan_tick(wallets: dict[str, str], st: dict,
              journal_path: str = JOURNAL, now: float | None = None) -> list[dict]:
    """Satu tick: eth_getLogs sejak last_block, filter wallet shortlist, journal.
    Return rows baru."""
    now = now or time.time()
    latest = int(_rpc("eth_blockNumber", []), 16)
    last = st.get("last_block")
    if last is None:
        last = latest - BLOCK_RANGE  # start: window terakhir saja
    # K71h: clamp gap — getLogs range >20K blocks = RPC timeout (kasus nyata:
    # state stuck 11/09 → gap 3.3M blocks → timeout diam-diam → 0 event
    # selama 4 hari). Mulai dari latest-20K + log gap.
    if latest - last > 2000:
        import sys as _sys
        print(f"[LOGWATCHER] gap {latest-last:,} blocks > 2K — clamp backfill "
              f"(K71h-2: RPC limit 10K logs; router ~1/block; state stuck "
              f"{(latest-last)*2/3600:.0f} jam) → mulai dari latest-2000", file=_sys.stderr)
        last = latest - 2000
    from_blk = max(1, min(last + 1, latest))  # K59: clamp ≥1 (test latest kecil)
    to_blk = latest
    if from_blk > to_blk:
        return []

    rows = []
    seen = set(st.get("seen_tx", []))
    # K59c: SWAP log router pons TANPA filter wallet → wallet di-DATA, difilter python
    try:
        logs = _rpc("eth_getLogs", [{"fromBlock": hex(from_blk),
                                      "toBlock": hex(to_blk),
                                      "topics": [TOPIC_SWAP_ROUTER]}])
    except Exception as e:
        # K71h-2: getLogs gagal → MAJUKAN last_block (jangan stuck!
        # akar masalah 4 hari: error diam-diam + last_block tidak maju)
        import sys as _sys
        print(f"[LOGWATCHER] getLogs error ({str(e)[:60]}) → majukan "
              f"last_block ke {to_blk} (chunk-skip)", file=_sys.stderr)
        st["last_block"] = to_blk
        return rows
    for lg in logs:
        tx = lg.get("transactionHash") or ""
        if tx in seen:
            continue
        seen.add(tx)
        # wallet di-DATA: Swap(...) data = [wallet, tokenIn, tokenOut, ...] — cari
        # address shortlist di seluruh DATA+topics (robust utk variasi ABI)
        blob = (lg.get("data", "") + "".join(lg.get("topics", []))).lower()
        match = None
        for w in wallets:
            if w[2:] in blob:
                match = w
                break
        if match is None:
            continue
        wallet = match
        tag = wallets[wallet]
        blk = int(lg["blockNumber"], 16)
        try:
            blk_data = _rpc("eth_getBlockByNumber", [hex(blk), False])
            blk_time = int(blk_data["timestamp"], 16)
        except Exception:
            blk_time = now
        detect_delay = max(0.0, now - blk_time)
        data_words = [lg["data"][2:][i:i+64] for i in range(0, max(0, len(lg.get("data", "")) - 2), 64)]
        qty = 0.0
        try:
            if len(data_words) > 1:
                qty = int(data_words[1], 16) / 1e18
        except Exception:
            pass
        row = {"ts_detected": now, "wallet": wallet, "wallet_tag": tag,
               "event": "SWAP", "curve": lg["address"], "tx": tx, "block": blk,
               "block_time": blk_time, "detect_delay_s": detect_delay,
               "wallet_px": None, "market_px_at_detect": None,
               "px_drift_pct": None, "quote_eth": qty}
        journal_write(row, journal_path)
        rows.append(row)
    st["last_block"] = to_blk
    st["seen_tx"] = list(seen)
    return rows


def run(watch_seconds: int | None = None, poll_s: int = POLL_S) -> int:
    """Loop utama: scan terus sampai watch_seconds habis (None = forever)."""
    wallets = load_wallets()
    st = load_state()
    start = time.time()
    n = 0
    while True:
        try:
            rows = scan_tick(wallets, st)
            save_state(st)
            n += len(rows)
            for r in rows:
                t = datetime.fromtimestamp(r["ts_detected"], tz=timezone.utc)
                print(f"[{t:%H:%M:%S}] {r['event']} {r['wallet_tag']:<16} "
                      f"delay={r['detect_delay_s']:.0f}s eth={r['quote_eth']:.3f}")
        except Exception as e:
            print(f"[logwatcher] tick err: {e}", flush=True)
        if watch_seconds is not None and time.time() - start >= watch_seconds:
            break
        time.sleep(poll_s)
    return n
