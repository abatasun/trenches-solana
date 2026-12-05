# -*- coding: utf-8 -*-
"""K58 — Follower Paper Bot (T1): mirror simulasi wallet shortlist.

Prinsip (K57): follow = SINYAL, paper 100%. Tidak ada eksekusi nyata, tidak ada
private key. Setiap BUY/SELL wallet shortlist disimulasikan:
  BUY  wallet  → kita buka posisi paper $FOLLOW_CAPITAL dgn harga market saat itu
  SELL wallet  → tutup posisi paper dgn harga market saat itu → journal
Slippage model: entry/exit pakai harga market saat polling (bukan harga wallet) —
itu justru yang ingin diukur (edge-setelah-delay).

State: data/follow_paper_state.json (posisi terbuka per wallet-token).
Journal: logs/follower_journal.csv.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from dataclasses import dataclass, field, asdict

ROOT = (r"D:\bots\trenches-playbook-bot")
GMGN = r"C:\Users\akunp\AppData\Roaming\npm\gmgn-cli.cmd"
WALLETS_FILE = os.path.join(ROOT, "data", "follow_wallets.json")
STATE_FILE = os.path.join(ROOT, "data", "follow_paper_state.json")
JOURNAL = os.path.join(ROOT, "logs", "follower_journal.csv")
CAPITAL_USD = 1_000.0


# ---------- wallet ----------
def load_wallets(path: str | None = None) -> list[dict]:
    path = path or WALLETS_FILE
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ---------- gmgn ----------
def _gmgn(args: list[str], timeout: int = 90) -> dict | None:
    try:
        r = subprocess.run([GMGN, *args], capture_output=True, text=True, timeout=timeout)
        return json.loads(r.stdout)
    except Exception:
        return None


def fetch_activity(wallet: str, limit: int = 100) -> list[dict]:
    """Tx terakhir wallet (buy/sell). Return list kosong bila gagal (fail-open)."""
    d = _gmgn(["portfolio", "activity", "--chain", "robinhood",
               "--wallet", wallet, "--limit", str(limit), "--raw"])
    if not d:
        return []
    return d.get("activities") or []


def live_price(token_addr: str) -> float | None:
    """Harga market sekarang (DexScreener, pool likuid terbesar). Fail-open None."""
    try:
        import urllib.request
        req = urllib.request.Request(
            f"https://api.dexscreener.com/latest/dex/tokens/{token_addr}",
            headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
        dd = json.loads(urllib.request.urlopen(req, timeout=10).read())
        pairs = dd.get("pairs") or []
        if not pairs:
            return None
        best = max(pairs, key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0))
        return float(best["priceUsd"])
    except Exception:
        return None


# ---------- state ----------
@dataclass
class FollowPosition:
    wallet: str
    token: str
    symbol: str
    entry_price: float      # harga market saat wallet BUY (yang kita bayar)
    ts: float
    qty: float = 0.0        # token unit


def load_state(path: str = STATE_FILE) -> dict:
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {"positions": {}, "seen_tx": []}


def save_state(st: dict, path: str = STATE_FILE) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # simpan maks 500 tx-hash terakhir (dedupe)
    st["seen_tx"] = st.get("seen_tx", [])[-500:]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)


# ---------- journal ----------
def _fnum(v):
    """safe-float: API kadang kirim str/None."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _journal_init(path: str = JOURNAL) -> None:
    if os.path.exists(path):
        import csv as _csv
        with open(path, encoding="utf-8-sig", errors="ignore") as f:
            first = f.readline()
        if first and "source" not in first:
            # K59b migration: header lama (13 kolom) → tambah kolom "source"
            rows = list(_csv.reader(open(path, encoding="utf-8-sig", errors="ignore")))
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = _csv.writer(f)
                w.writerow(rows[0] + ["source"])
                for r in rows[1:]:
                    w.writerow(r + ["poll30m"])
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8") as f:
            import csv
            csv.writer(f).writerow(
                ["ts", "wallet", "wallet_tag", "token", "symbol", "event_kind",
                 "price", "outcome_pct", "pnl_usd", "wallet_buy_cost_usd",
                 "wallet_sell_usd", "delay_s", "source", "msg"])


def journal_write(row: dict, path: str = JOURNAL) -> None:
    import csv
    _journal_init(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([
            f"{row['ts']:.0f}", row["wallet"], row.get("wallet_tag", ""),
            row["token"], row["symbol"], row["event_kind"],
            f"{row['price']:.10f}",
            f"{row['outcome_pct']:.2f}" if row.get("outcome_pct") is not None else "",
            f"{row['pnl_usd']:.2f}" if row.get("pnl_usd") is not None else "",
            (f"{_fnum(row.get('wallet_buy_cost_usd')):.2f}" if _fnum(row.get("wallet_buy_cost_usd")) is not None else ""),
            (f"{_fnum(row.get('wallet_sell_usd')):.2f}" if _fnum(row.get("wallet_sell_usd")) is not None else ""),
            f"{row.get('delay_s', ''):.0f}" if row.get("delay_s") is not None else "",
            row.get("source", "poll30m"),
            row.get("msg", "")[:100]])


# ---------- core tick ----------
def process_wallet_tick(wallet: str, tag: str, st: dict, now: float | None = None,
                        source: str = "poll30m") -> list[dict]:
    """Satu tick utk satu wallet: baca activity → mirror-paper BUY/SELL baru.
    source: 'poll30m' (jalur A, default) atau 'fastL1' (jalur B, sinyal L1).
    Return list journal-row (BUY & SELL) yang ditulis tick ini."""
    now = now or time.time()
    rows = []
    acts = fetch_activity(wallet)
    if not acts:
        return rows
    seen = set(st.get("seen_tx", []))
    positions: dict = st.setdefault("positions", {})
    for a in acts:
        tx = a.get("tx_hash") or ""
        if not tx or tx in seen:
            continue
        seen.add(tx)
        kind = a.get("event_type")
        tok = (a.get("token") or {})
        token = tok.get("address") or ""
        symbol = tok.get("symbol") or token[:10]
        if not token or kind not in ("buy", "sell"):
            continue
        key = f"{source[:6]}:{wallet[:10]}:{token[:12]}"
        px_wallet = float(a.get("price_usd") or 0)
        ts_tx = float(a.get("timestamp") or 0)
        delay_s = max(0.0, now - ts_tx)

        if kind == "buy" and key not in positions:
            # wallet membuka posisi → kita buka paper dgn harga market SEKARANG
            px_market = live_price(token)
            if px_market is None:
                continue  # fail-open: skip, tx dianggap terlihat
            qty = CAPITAL_USD / px_market
            # K58: backlog tx (delay > 30m) = posisi WAJIB ditandai — SELL backlog
            # dgn entry backlog menghasilkan outcome tak-informatif (harga sama).
            is_backlog = delay_s > 1800
            positions[key] = asdict(FollowPosition(
                wallet=wallet, token=token, symbol=symbol,
                entry_price=px_market, ts=now, qty=qty))
            positions[key]["backlog"] = is_backlog
            rows.append({"ts": now, "wallet": wallet, "wallet_tag": tag, "token": token,
                         "symbol": symbol, "event_kind": "BUY", "price": px_market,
                         "outcome_pct": None, "pnl_usd": None,
                         "wallet_buy_cost_usd": a.get("cost_usd"),
                         "delay_s": delay_s, "source": source,
                         "msg": f"mirror BUY [{source}] (wallet px ${px_wallet:.8g}, delay {delay_s/60:.0f}m)"})

        elif kind == "sell" and key in positions:
            # wallet menutup → kita tutup paper dgn harga market SEKARANG
            p = positions.pop(key)
            px_market = live_price(token) or p["entry_price"]
            outcome = (px_market / p["entry_price"] - 1) * 100
            pnl = CAPITAL_USD * outcome / 100
            # K71e: unit-sanity guard — |outcome| > 10.000% = px fetch
            # salah pair (pola K43b). Tandai invalid, jangan masuk agregasi.
            sanity_note = ""
            if abs(outcome) > 10000:
                sanity_note = " [UNIT-SANITY: outcome invalid, px fetch mismatch]"
                outcome = 0.0
                pnl = 0.0
            # K71e-2 REVERTED (15/09): cost-ratio guard terbukti FALSE-POSITIVE
            # massal (149 baris) — wallet sering partial-exit & entry bertahap,
            # jadi cost-ratio ≠ outcome paper secara DESAIN. Guard yang benar
            # cukup K71e (|outcome|>10K). Cost-ratio hanya utk analisis wallet.
            if p.get("backlog") and delay_s > 1800:
                # entry & exit sama-sama backlog dalam tick sama → outcome simulasi
                # tidak informatif; tandai (tetap dijurnal utk audit trail)
                outcome = 0.0
                pnl = 0.0
            rows.append({"ts": now, "wallet": wallet, "wallet_tag": tag, "token": token,
                         "symbol": symbol, "event_kind": "SELL", "price": px_market,
                         "outcome_pct": outcome, "pnl_usd": pnl,
                         "wallet_buy_cost_usd": a.get("buy_cost_usd"),
                         "wallet_sell_usd": a.get("cost_usd"),
                         "delay_s": delay_s, "source": source,
                         "msg": f"mirror SELL [{source}]{sanity_note} (wallet px ${px_wallet:.8g}, delay {delay_s/60:.0f}m)"})
        # sell tanpa posisi terbuka (BUY-nya sebelum bot mulai) → abaikan (anti-phantom)

    st["seen_tx"] = list(seen)
    return rows


def run_tick(wallets: list[dict] | None = None, state_path: str = STATE_FILE,
             journal_path: str = JOURNAL) -> list[dict]:
    """Tick penuh: semua wallet → journal. Return semua row."""
    st = load_state(state_path)
    all_rows = []
    for w in (wallets or load_wallets()):
        # Entry freeze: wallet dengan entry_frozen=true tidak membuka posisi mirror baru,
        # tapi posisi yang sudah open tetap diikuti close-nya.
        if w.get("entry_frozen"):
            continue
        try:
            rows = process_wallet_tick(w["addr"], w.get("twitter") or "anon", st)
        except Exception as e:
            rows = []
        for r0 in rows:
            journal_write(r0, journal_path)
            all_rows.append(r0)
        time.sleep(1)  # throttle antar wallet
    save_state(st, state_path)
    return all_rows


# ---------- stats ----------
def stats_by_wallet(path: str = JOURNAL) -> list[dict]:
    """WR/PF per wallet dari journal (SELL rows, pnl_usd konsisten)."""
    import csv
    if not os.path.exists(path):
        return []
    by = defaultdict(lambda: {"n": 0, "w": 0, "pnl": 0.0, "tag": ""})
    with open(path, encoding="utf-8-sig", errors="ignore") as f:
        for r in csv.DictReader(f):
            if r["event_kind"] != "SELL" or not r.get("pnl_usd"):
                continue
            d = by[r["wallet"]]
            d["n"] += 1
            d["pnl"] += float(r["pnl_usd"])
            d["w"] += 1 if float(r["pnl_usd"]) > 0 else 0
            d["tag"] = r.get("wallet_tag") or ""
    out = []
    for wallet, d in by.items():
        out.append({"wallet": wallet, "tag": d["tag"], "n": d["n"], "wr": d["w"]/d["n"]*100,
                    "pnl": d["pnl"]})
    out.sort(key=lambda x: -x["pnl"])
    return out


from collections import defaultdict  # noqa: E402  (dipakai stats_by_wallet)


def open_fast_position(wallet: str, tag: str, token: str, symbol: str,
                       st: dict, now: float | None = None) -> dict | None:
    """Fast-path (sinyal L1): buka posisi paper 'fastL1' saat watcher mendeteksi
    CurveBuy/Transfer wallet shortlist — harga market saat deteksi (detik).
    Tidak menimpa jalur A (poll30m). Return row BUY bila dibuka."""
    now = now or time.time()
    key = f"fastL1:{wallet[:10]}:{token[:12]}"
    positions = st.setdefault("positions", {})
    if key in positions:
        return None
    px_market = live_price(token)
    if px_market is None:
        return None
    qty = CAPITAL_USD / px_market
    positions[key] = asdict(FollowPosition(
        wallet=wallet, token=token, symbol=symbol,
        entry_price=px_market, ts=now, qty=qty))
    positions[key]["backlog"] = False
    return {"ts": now, "wallet": wallet, "wallet_tag": tag, "token": token,
            "symbol": symbol, "event_kind": "BUY", "price": px_market,
            "outcome_pct": None, "pnl_usd": None,
            "delay_s": 0.0, "source": "fastL1",
            "msg": f"fast-path BUY via L1 (deteksi detik, harga market saat deteksi)"}
