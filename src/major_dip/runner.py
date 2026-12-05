"""Major Dip runner — fetch bars 4h, feed machine, journal, Telegram alert."""
from __future__ import annotations

import json
import os
import time
import urllib.request
from pathlib import Path

from .config import MDConfig
from .machine import MajorDipMachine, Bar
from .state import load_state, save_state, journal, init_journal, MDState

ROOT = Path(__file__).resolve().parent.parent.parent


def _tg_send(text: str) -> None:
    try:
        token = os.environ.get("TELEGRAM_BOT_TOKEN")
        chat = os.environ.get("TELEGRAM_CHAT_ID")
        env_path = ROOT / ".env"
        if (not token or not chat) and env_path.exists():
            for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("TELEGRAM_BOT_TOKEN="):
                    token = line.split("=", 1)[1].strip()
                elif line.startswith("TELEGRAM_CHAT_ID="):
                    chat = line.split("=", 1)[1].strip()
        if not token or not chat:
            return
        data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
        urllib.request.urlopen(urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage", data=data), timeout=10)
    except Exception:
        pass


def fetch_bars_4h(cfg: MDConfig, pool: str, limit: int = 60) -> list[Bar] | None:
    """OHLCV 4h dari Gecko (terbaru 60 bar). None = gagal."""
    try:
        req = urllib.request.Request(
            f"{cfg.geckoterminal_base}/networks/{cfg.network}/pools/{pool}/ohlcv/hour"
            f"?aggregate=4&limit={limit}&currency=usd",
            headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
        rows = json.loads(urllib.request.urlopen(req, timeout=25).read())[
            "data"]["attributes"]["ohlcv_list"]
        rows.sort()
        return [Bar(r[0], r[1], r[2], r[3], r[4], r[5]) for r in rows]
    except Exception:
        return None


def get_price_now(cfg: MDConfig, pool: str) -> float | None:
    try:
        req = urllib.request.Request(
            f"{cfg.geckoterminal_base}/networks/{cfg.network}/pools/{pool}",
            headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
        a = json.loads(urllib.request.urlopen(req, timeout=25).read())["data"]["attributes"]
        px = float(a.get("base_token_price_usd") or 0)
        return px if px > 0 else None
    except Exception:
        return None


def run_forever(cfg: MDConfig | None = None) -> int:
    cfg = cfg or MDConfig()
    state = load_state()
    init_journal()

    from .universe import discover_major_pools
    universe = discover_major_pools(cfg)
    if not universe:
        print("Major Dip: tidak ada pool MAJOR yang lolos gate — cek universe gate.")
        return 1
    print(f"Major Dip Reclaim — {len(universe)} pool MAJOR | capital ${cfg.capital_usd:,.0f} "
          f"| pump {cfg.pump_pct:.0f}%/retrace {cfg.retrace_pct:.0f}%/TP +{cfg.tp_pct:.0f}%/SL {cfg.sl_pct:.0f}%")
    print("PAPER ONLY. Machines per token (state in-memory per run).\n")

    machines: dict[str, MajorDipMachine] = {
        u["token"]: MajorDipMachine(u["token"], u["symbol"], cfg) for u in universe
    }
    pool_of = {u["token"]: u["pair"] for u in universe}

    while True:
        for token, m in machines.items():
            bars = fetch_bars_4h(cfg, pool_of[token])
            if not bars:
                print(f"[{time.strftime('%H:%M')}] {m.symbol}: fetch gagal — retry 5m")
                continue
            ev = None
            for b in bars[-2:]:  # feed 2 bar terakhir (bar baru + sebelumnya utk context)
                ev = m.on_bar(b)
            if ev:
                kind = ev["kind"]
                emoji = "🟢" if kind == "BUY" else "🔴"
                row = {"ts": time.time(), "kind": kind, "token": ev["token"][:12],
                       "price": ev["price"], "usd": ev["usd"],
                       "equity": state.capital_usdc, "msg": ev.get("msg", "")}
                if kind == "SELL":
                    state.trade_count += 1
                    if ev["usd"] > 0:
                        state.wins += 1
                    state.capital_usdc += ev["usd"]
                    state.realized_pnl_usd += ev["usd"]
                    state.peak_equity_usd = max(state.peak_equity_usd, state.capital_usdc)
                    row["trade_count"] = state.trade_count
                    row["wins"] = state.wins
                    row["realized"] = state.realized_pnl_usd
                journal(row)
                save_state(state)
                msg = (f"{emoji} [MAJOR-DIP] {kind} {ev['symbol']} @ ${ev['price']:,.6f} | "
                       f"{ev.get('msg','')}")
                if kind == "SELL":
                    msg += f" | PnL {ev['usd']:+,.2f} | equity ${state.capital_usdc:,.2f}"
                _tg_send(msg)
                print(f"[{time.strftime('%H:%M')}] {msg}")
        time.sleep(cfg.interval_s)
