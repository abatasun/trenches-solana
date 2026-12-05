# -*- coding: utf-8 -*-
"""K65a — Insider Sniper Bot (paper): jalur C.

Konsep 0xwhrrari terverifikasi (K64): wallet insider-grade membeli
token yang sedang drawdown besar = sinyal bottom.

Komponen:
  1. Insider-grade flag: WR>=90%, bal>=10ETH, tokens<=10, EOA,
     bukan sandwich_bot
  2. Bottom signal: insider-grade beli token + drawdown >=25% dari 24h-high
  3. Paper execution: posisi $1.000 di harga market saat deteksi
     (source 'insider' — jalur C, terpisah dari poll30m & fastL1)

Integrasi: cron terpisah (insider_sniper_tick.py), state sendiri.
TANPA eksekusi nyata / private key.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.request
from dataclasses import asdict, dataclass

ROOT = (r"C:\Users\akunp\.cursor\projects\empty-window\trenches-playbook-bot")
GMGN = r"C:\Users\akunp\AppData\Roaming\npm\gmgn-cli.cmd"
JOURNAL = os.path.join(ROOT, "logs", "follower_journal.csv")  # jalur C masuk journal sama
STATE_FILE = os.path.join(ROOT, "data", "insider_sniper_state.json")
WALLETS_FILE = os.path.join(ROOT, "data", "follow_wallets.json")
CAPITAL_USD = 1000.0
DRAWDOWN_MIN = 25.0     # % dari 24h-high
INSIDER_BAL_ETH = 10.0
MAX_TOKENS_INSIDER = 10


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def gmgn_json(args: list, timeout: int = 60):
    # K71d: TimeoutExpired di-catch (rate-limit GMGN membuat cron rc=1)
    try:
        r = subprocess.run([GMGN] + args, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None
    i = r.stdout.find("{")
    if i == -1:
        return None
    try:
        return json.loads(r.stdout[i:])
    except Exception:
        return None


def is_insider(addr: str) -> tuple[bool, dict | None]:
    """Insider-grade: WR>=90%, bal>=10ETH, tokens<=10, bukan sandwich."""
    d = gmgn_json(["portfolio", "stats", "--chain", "robinhood", "--raw", "--wallet", addr])
    if not d:
        return False, None
    ps = d.get("pnl_stat") or {}
    bal = _f(d.get("native_balance")) or 0
    wr = (_f(ps.get("winrate")) or 0) * 100
    ntok = int(_f(ps.get("token_num")) or 0)
    common = d.get("common") or {}
    tags = [t.lower() for t in (common.get("tags") or [])]
    if any("sandwich" in t or "mev" in t for t in tags):
        return False, {"reason": "sandwich/mev bot", "bal": bal, "wr": wr}
    ok = bal >= INSIDER_BAL_ETH and wr >= 90 and 0 < ntok <= MAX_TOKENS_INSIDER
    return ok, {"bal": bal, "wr": wr, "ntok": ntok, "tags": tags}


def load_state(path: str = STATE_FILE) -> dict:
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {"insiders": {}, "positions": {}, "seen_tx": [], "alerted_tokens": {}}


def save_state(st: dict, path: str = STATE_FILE) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    st["seen_tx"] = st.get("seen_tx", [])[-1000:]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(st, f)


def live_px(token: str):
    try:
        req = urllib.request.Request(
            f"https://api.dexscreener.com/latest/dex/tokens/{token}",
            headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
        dd = json.loads(urllib.request.urlopen(req, timeout=8).read())
        pairs = dd.get("pairs") or []
        if not pairs:
            return None, None, None
        best = max(pairs, key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0))
        px = float(best["priceUsd"])
        chg24 = _f(best.get("priceChange", {}).get("h24"))
        vol = _f(best.get("volume", {}).get("h24"))
        return px, chg24, vol
    except Exception:
        return None, None, None


def journal_write(row: dict, path: str = JOURNAL) -> None:
    import csv
    exists = os.path.exists(path)
    if not exists:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(
                ["ts", "wallet", "wallet_tag", "token", "symbol", "event_kind",
                 "price", "outcome_pct", "pnl_usd", "wallet_buy_cost_usd",
                 "wallet_sell_usd", "delay_s", "source", "msg"])
    with open(path, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([
            f"{row['ts']:.0f}", row["wallet"], row.get("wallet_tag", ""),
            row["token"], row["symbol"], row["event_kind"],
            f"{row['price']:.10f}",
            f"{row['outcome_pct']:.2f}" if row.get("outcome_pct") is not None else "",
            f"{row['pnl_usd']:.2f}" if row.get("pnl_usd") is not None else "",
            row.get("wallet_buy_cost_usd", "") or "",
            row.get("wallet_sell_usd", "") or "",
            f"{row['delay_s']:.0f}" if row.get("delay_s") is not None else "",
            row.get("source", "insider"),
            row.get("msg", "")[:100]])


def open_insider_position(whale: str, whale_tag: str, token: str, symbol: str,
                          st: dict, now: float, drawdown: float,
                          insider_note: str) -> dict | None:
    """Buka posisi paper jalur C (source 'insider')."""
    key = f"insider:{whale[:10]}:{token[:12]}"
    if key in st["positions"]:
        return None
    px, chg24, vol = live_px(token)
    if px is None:
        return None
    st["positions"][key] = {"wallet": whale, "token": token, "symbol": symbol,
                            "entry_price": px, "ts": now,
                            "qty": CAPITAL_USD / px, "drawdown_at_entry": drawdown}
    return {"ts": now, "wallet": whale, "wallet_tag": whale_tag, "token": token,
            "symbol": symbol, "event_kind": "BUY", "price": px,
            "outcome_pct": None, "pnl_usd": None, "delay_s": 0.0,
            "source": "insider", "msg":
            f"INSIDER-SNIPER BUY [{insider_note}] drawdown={drawdown:.0f}% px=${px:.8g}"}


def close_insider_position(whale: str, token: str, st: dict, now: float,
                           symbol: str = "") -> dict | None:
    """Wallet insider sell token → tutup posisi paper kita (outcome live)."""
    key = f"insider:{whale[:10]}:{token[:12]}"
    pos = st["positions"].pop(key, None)
    if not pos:
        return None
    px, _, _ = live_px(token)
    if px is None:
        px = pos["entry_price"]
    oc = (px / pos["entry_price"] - 1) * 100
    return {"ts": now, "wallet": whale, "wallet_tag": "", "token": token,
            "symbol": symbol or pos["symbol"], "event_kind": "SELL", "price": px,
            "outcome_pct": oc, "pnl_usd": CAPITAL_USD * oc / 100,
            "delay_s": 0.0, "source": "insider",
            "msg": f"INSIDER-SNIPER SELL (wallet exit, oc {oc:+.1f}%)"}
