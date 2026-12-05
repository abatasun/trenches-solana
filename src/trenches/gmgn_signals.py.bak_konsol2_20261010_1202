"""GMGN signals — tahap 3: SM Exit Signal + KOL Call Signal + discovery.

Semua observasional (paper): sinyal dicatat untuk evaluasi, TIDAK memicu trade.

- SM Exit Signal  : agregat sell smart money = early warning sebelum retrace
  (kebalikan dari SM buy feed yang terbukti no-edge saat dikejar)
- KOL Call Signal : call KOL di GMGN platform (RH chain didukung) — pembanding caller
- Newly Created / Migrated Screener : discovery RH (saat ini 0 hasil RH —
  feed mengikuti launchpad Solana; dicek ulang berkala)
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from .gmgn_enrich import _cmd, _run

JOURNAL = Path(r"C:\Users\akunp\.cursor\projects\empty-window\trenches-playbook-bot"
               r"\logs\gmgn_signals.jsonl")


def _parse_trades(j) -> list[dict]:
    lst = j.get("list") or []
    out = []
    for t in lst:
        out.append({
            "maker": t.get("maker"),
            "token": t.get("token_address") or (t.get("base_token") or {}).get("address"),
            "symbol": (t.get("base_token") or {}).get("symbol"),
            "amount_usd": t.get("amount_usd"),
            "price_usd": t.get("price_usd"),
            "ts": t.get("timestamp") or t.get("trade_ts"),
        })
    return out


def sm_exit_signal(chain: str = "robinhood") -> list[dict]:
    """SM sell trades terakhir → deteksi agregat dump per token (>=3 SM wallet jual
    token sama dalam window). Return list {token, symbol, n_sells, total_usd}."""
    j = _run(["track", "smartmoney", "--chain", chain, "--side", "sell", "--raw"])
    if not j:
        return []
    trades = _parse_trades(j)
    from collections import defaultdict
    agg = defaultdict(lambda: {"n": 0, "usd": 0.0, "symbol": "?"})
    for t in trades:
        if not t["token"]:
            continue
        a = agg[t["token"]]
        a["n"] += 1
        a["usd"] += float(t.get("amount_usd") or 0)
        if t.get("symbol"):
            a["symbol"] = t["symbol"]
    signals = [
        {"token": tok, "symbol": v["symbol"], "n_sm_sells": v["n"],
         "total_usd": round(v["usd"], 2)}
        for tok, v in agg.items() if v["n"] >= 3
    ]
    signals.sort(key=lambda s: -s["total_usd"])
    return signals


def kol_call_signal(chain: str = "robinhood") -> list[dict]:
    """KOL call events di GMGN (RH didukung). Return list call dgn trigger vs ATH."""
    j = _run(["market", "signal", "--chain", chain, "--signal-type", "13", "--raw"])
    if not j:
        return []
    lst = j if isinstance(j, list) else (j.get("list") or j.get("data") or [])
    out = []
    for s in lst:
        mc_now = float(s.get("market_cap") or 0)
        ath = float(s.get("ath") or 0)
        out.append({
            "token": s.get("token_address"),
            "trigger_mc": float(s.get("trigger_mc") or 0),
            "mc_now": mc_now,
            "ath": ath,
            "drawdown_from_ath_pct": round((mc_now / ath - 1) * 100, 1) if ath else None,
            "trigger_at": s.get("trigger_at"),
        })
    return out


def log_signals(kind: str, signals: list[dict]) -> None:
    """Append sinyal ke jsonl untuk evaluasi (jangan duplikat per hari)."""
    if not signals:
        return
    today = time.strftime("%Y-%m-%d")
    JOURNAL.parent.mkdir(parents=True, exist_ok=True)
    with open(JOURNAL, "a", encoding="utf-8") as f:
        for s in signals:
            f.write(json.dumps({"ts": time.time(), "day": today,
                                "kind": kind, **s}) + "\n")


def run_all(chain: str = "robinhood") -> str:
    lines = [f"📡 GMGN Signals ({chain}) — {time.strftime('%d/%m %H:%M')}"]
    exits = sm_exit_signal(chain)
    mass = [s for s in exits if s["n_sm_sells"] >= 3]
    if mass:
        lines.append("  🚨 SM EXIT (>=3 wallet jual):")
        for s in mass[:5]:
            lines.append(f"     {s['symbol']:<12} {s['n_sm_sells']} SM sell, ${s['total_usd']:,.0f}")
        log_signals("sm_exit", mass)
    calls = kol_call_signal(chain)
    if calls:
        lines.append(f"  KOL calls aktif: {len(calls)} (trigger→now: " +
                     ", ".join(f"${c['trigger_mc']:,.0f}→${c['mc_now']:,.0f}" for c in calls[:3]) + ")")
        log_signals("kol_call", calls)
    if not mass and not calls:
        lines.append("  tidak ada sinyal aktif")
    return "\n".join(lines)
