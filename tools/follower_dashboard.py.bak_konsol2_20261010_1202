# -*- coding: utf-8 -*-
"""K60b — Live Dashboard Bot Mirroring (real-time tracking website).

Generate logs/follower_dashboard.html — auto-refresh tiap 30 detik (meta).
Data: follower_journal.csv + follow_paper_state.json + logwatcher_journal.csv
+ live price DexScreener (per token open position).

Jalankan: python tools/follower_dashboard.py  → buka file di browser.
Cron-able juga (regenerate berkala).
"""
from __future__ import annotations

import csv
import json
import os
import time
import urllib.request
from collections import defaultdict

ROOT = (r"C:\Users\akunp\.cursor\projects\empty-window\trenches-playbook-bot")
JOURNAL = os.path.join(ROOT, "logs", "follower_journal.csv")
STATE_FILE = os.path.join(ROOT, "data", "follow_paper_state.json")
LW_JOURNAL = os.path.join(ROOT, "logs", "logwatcher_journal.csv")
WALLETS_FILE = os.path.join(ROOT, "data", "follow_wallets.json")
OUT = os.path.join(ROOT, "logs", "follower_dashboard.html")
CAPITAL = 1000.0


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def live_prices(token_addrs: list[str]) -> dict[str, float]:
    """Batch live price DexScreener (1 call per token, cache via caller)."""
    out = {}
    for addr in token_addrs:
        try:
            req = urllib.request.Request(
                f"https://api.dexscreener.com/latest/dex/tokens/{addr}",
                headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
            dd = json.loads(urllib.request.urlopen(req, timeout=8).read())
            pairs = dd.get("pairs") or []
            if pairs:
                best = max(pairs, key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0))
                out[addr] = float(best["priceUsd"])
        except Exception:
            pass
    return out


def collect() -> dict:
    # wallets meta
    wallets = {}
    if os.path.exists(WALLETS_FILE):
        with open(WALLETS_FILE, encoding="utf-8") as f:
            for w in json.load(f):
                wallets[w["addr"]] = w.get("twitter") or "anon"

    # journal rows
    rows = []
    if os.path.exists(JOURNAL):
        with open(JOURNAL, encoding="utf-8-sig", errors="ignore") as f:
            rows = list(csv.DictReader(f))

    # state positions
    positions = {}
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as f:
            st = json.load(f)
        positions = st.get("positions", {})

    # logwatcher
    lw_rows = []
    if os.path.exists(LW_JOURNAL):
        with open(LW_JOURNAL, encoding="utf-8-sig", errors="ignore") as f:
            lw_rows = list(csv.DictReader(f))

    # ---- per wallet stats (closed) ----
    per_wallet = defaultdict(lambda: {"n": 0, "w": 0, "pnl": 0.0, "tag": "", "source": "poll30m"})
    for r in rows:
        if r["event_kind"] != "SELL" or not r.get("pnl_usd"):
            continue
        # K79: guard outcome absurd (journal corruption, K71e parity)
        try:
            if abs(float(r["outcome_pct"] or 0)) > 10000:
                continue
        except (TypeError, ValueError):
            continue
            continue
        if r.get("wallet") == "0xtest":
            continue
        d = per_wallet[r["wallet"]]
        d["n"] += 1
        d["pnl"] += float(r["pnl_usd"])
        d["w"] += 1 if float(r["pnl_usd"]) > 0 else 0
        d["tag"] = r.get("wallet_tag") or "anon"
        d["source"] = r.get("source") or "poll30m"
    wallet_stats = [{"addr": w[:12] + "…", "full": w, "tag": d["tag"],
                     "n": d["n"], "wr": d["w"]/d["n"]*100 if d["n"] else 0,
                     "pnl": d["pnl"],
                     "pf": None}
                    for w, d in per_wallet.items()]
    for w0 in wallet_stats:
        w_full = [r for r in rows if r["wallet"] == w0["full"] and r["event_kind"] == "SELL"
                  and r.get("pnl_usd")]
        gw = sum(float(r["pnl_usd"]) for r in w_full if float(r["pnl_usd"]) > 0)
        gl = sum(abs(float(r["pnl_usd"])) for r in w_full if float(r["pnl_usd"]) < 0)
        w0["pf"] = (gw/gl) if gl else (99.9 if gw > 0 else None)  # K60i: tanpa loss tapi ada win = 99.9 (cap tampilan)

    # ---- open positions + unrealized ----
    token_addrs = list({v["token"] for v in positions.values()})
    px_map = live_prices(token_addrs)
    open_list = []
    unreal_by_src = defaultdict(float)
    total_unreal = 0.0
    for key, v in positions.items():
        src = key.split(":")[0] if key[:6] in ("poll30", "fastL1") else "poll30m"
        px = px_map.get(v["token"])
        pl_pct = (px/v["entry_price"] - 1)*100 if px else None
        pl_usd = CAPITAL*(pl_pct/100) if pl_pct is not None else None
        if pl_usd is not None:
            unreal_by_src[src] += pl_usd
            total_unreal += pl_usd
        open_list.append({
            "key": key, "symbol": v["symbol"], "src": src,
            "wallet": wallets.get(v["wallet"], v["wallet"][:10]),
            "entry": v["entry_price"], "live": px,
            "pl_pct": pl_pct, "pl_usd": pl_usd,
            "age_h": (time.time() - v["ts"])/3600,
        })
    open_list.sort(key=lambda o: -(o["pl_usd"] if o["pl_usd"] is not None else -1e18))

    # ---- closed summary per source ----
    closed_by_src = defaultdict(lambda: {"n": 0, "w": 0, "pnl": 0.0})
    for r in rows:
        if r["event_kind"] != "SELL" or not r.get("pnl_usd"):
            continue
        # K79: guard outcome absurd (journal corruption, K71e parity)
        try:
            if abs(float(r["outcome_pct"] or 0)) > 10000:
                continue
        except (TypeError, ValueError):
            continue
            continue
        if r.get("wallet") == "0xtest":
            continue
        src = r.get("source") or "poll30m"
        d = closed_by_src[src]
        d["n"] += 1
        d["pnl"] += float(r["pnl_usd"])
        d["w"] += 1 if float(r["pnl_usd"]) > 0 else 0
    closed_summary = [{"src": s, "n": d["n"], "wr": d["w"]/d["n"]*100 if d["n"] else 0,
                       "pnl": d["pnl"]} for s, d in closed_by_src.items()]

    # ---- realized total ----
    realized = sum(c["pnl"] for c in closed_summary)

    return {
        "generated": time.strftime("%d/%m %H:%M:%S"),
        "wallet_stats": wallet_stats,
        "open": open_list,
        "closed_by_src": closed_summary,
        "unreal_by_src": dict(unreal_by_src),
        "total_unreal": total_unreal,
        "realized": realized,
        "total_equity": realized + total_unreal,
        "lw_count": len(lw_rows),
        "prices": px_map,
    }


def w0_rows(rows):
    return rows


HTML = """<!doctype html>
<html lang="id"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="30">
<title>Follower Paper Bot — Live Tracking</title>
<style>
body{background:#0b0e08;color:#e8e8e0;font-family:ui-monospace,Consolas,monospace;margin:0;padding:16px}
h1{color:#ccff00;font-size:20px;margin:0 0 4px} .sub{color:#888;font-size:11px;margin-bottom:14px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px;margin-bottom:18px}
.card{background:#11150c;border:1px solid #2a3320;border-radius:8px;padding:10px 14px}
.card .l{font-size:10px;color:#777;text-transform:uppercase;letter-spacing:1px}
.card .v{font-size:22px;font-weight:bold;margin-top:2px}
.pos{color:#ccff00}.neg{color:#ff5555}.neu{color:#e8e8e0}
h2{color:#ccff00;font-size:14px;border-bottom:1px solid #2a3320;padding-bottom:4px}
table{width:100%;border-collapse:collapse;font-size:12px;margin-bottom:20px}
th{color:#888;text-align:left;padding:4px 8px;border-bottom:1px solid #2a3320;font-size:10px;text-transform:uppercase}
td{padding:4px 8px;border-bottom:1px solid #1a1f14}
.r{text-align:right}
.badge{display:inline-block;padding:1px 7px;border-radius:9px;font-size:10px}
.bA{background:#1a2a1a;color:#8f8}.bB{background:#2a1a2a;color:#c8f}
.warn{background:#2a1a0c;border:1px solid #553311;border-radius:8px;padding:8px 12px;font-size:11px;color:#cc9933;margin-bottom:16px}
</style></head><body>
<h1>🎯 Follower Paper Bot — Live Tracking</h1>
<div class="sub">generated {generated} · auto-refresh 30s · PAPER $1.000/posisi · tanpa eksekusi nyata</div>
<div class="warn">⚠️ {n_open} posisi open · unrealized {unreal_f} · sample {n_closed} closed — belum bukti konsistensi (butuh 2 minggu)</div>
<div class="grid">
 <div class="card"><div class="l">Realized P/L</div><div class="v {realized_cls}">{realized_f}</div></div>
 <div class="card"><div class="l">Unrealized (open)</div><div class="v {unreal_cls}">{unreal_f}</div></div>
 <div class="card"><div class="l">Total Equity</div><div class="v neu">{equity_f}</div></div>
 <div class="card"><div class="l">Posisi Open</div><div class="v neu">{n_open}</div></div>
 <div class="card"><div class="l">L1 Events Rekam</div><div class="v neu">{lw_count}</div></div>
</div>
<h2>Per Jalur (A/B)</h2>
<table><tr><th>Jalur</th><th class="r">Closed</th><th class="r">Winrate</th><th class="r">Closed P/L</th><th class="r">Unrealized</th></tr>
{rows_src}
</table>
<h2>Open Positions ({n_open})</h2>
<table><tr><th>Jalur</th><th>Wallet</th><th>Symbol</th><th class="r">Entry</th><th class="r">Live</th><th class="r">P/L %</th><th class="r">P/L $</th><th class="r">Umur (j)</th></tr>
{rows_open}
</table>
<h2>Per Wallet (closed)</h2>
<table><tr><th>Wallet</th><th>Tag</th><th class="r">Closed</th><th class="r">Winrate</th><th class="r">P/L</th><th class="r">PF</th></tr>
{rows_wallet}
</table>
</body></html>"""


def render(d: dict) -> str:
    def cls(v):
        return "pos" if v > 0 else ("neg" if v < 0 else "neu")
    def fm(v):
        return f"{v:+,.0f}"
    rows_src = ""
    for c in d["closed_by_src"]:
        u = d["unreal_by_src"].get(c["src"], 0)
        rows_src += (f"<tr><td>{c['src']}</td><td class='r'>{c['n']}</td>"
                     f"<td class='r'>{c['wr']:.0f}%</td>"
                     f"<td class='r {cls(c['pnl'])}'>{fm(c['pnl'])}</td>"
                     f"<td class='r {cls(u)}'>{fm(u)}</td></tr>")
    rows_open = ""
    for o in d["open"]:
        pl_cls = cls(o["pl_usd"] or 0)
        rows_open += (f"<tr><td><span class='badge b{'A' if o['src']=='poll30m' else 'B'}'>{o['src']}</span></td>"
                      f"<td>{o['wallet'][:14]}</td><td>{o['symbol'][:12]}</td>"
                      f"<td class='r'>{o['entry']:.8g}</td>"
                      f"<td class='r'>{('%s' % ('%.8g' % o['live'])) if o['live'] else '—'}</td>"
                      f"<td class='r {cls(o['pl_pct'] or 0)}'>{('%+.1f%%' % o['pl_pct']) if o['pl_pct'] is not None else '—'}</td>"
                      f"<td class='r {pl_cls}'>{fm(o['pl_usd']) if o['pl_usd'] is not None else '—'}</td>"
                      f"<td class='r'>{o['age_h']:.1f}</td></tr>")
    rows_wallet = ""
    for w in sorted(d["wallet_stats"], key=lambda x: -x["pnl"]):
        pfs = f"{w['pf']:.2f}" if w["pf"] else "—"
        rows_wallet += (f"<tr><td>{w['addr']}</td><td>{w['tag']}</td>"
                        f"<td class='r'>{w['n']}</td><td class='r'>{w['wr']:.0f}%</td>"
                        f"<td class='r {cls(w['pnl'])}'>{fm(w['pnl'])}</td>"
                        f"<td class='r'>{pfs}</td></tr>")
    out = HTML
    for k, v in {
        "{generated}": d["generated"], "{n_open}": str(len(d["open"])),
        "{unreal_f}": fm(d["total_unreal"]), "{realized_f}": fm(d["realized"]),
        "{equity_f}": fm(d["total_equity"]),
        "{realized_cls}": cls(d["realized"]), "{unreal_cls}": cls(d["total_unreal"]),
        "{lw_count}": str(d["lw_count"]),
        "{n_closed}": str(sum(c["n"] for c in d["closed_by_src"])),
        "{rows_src}": rows_src, "{rows_open}": rows_open, "{rows_wallet}": rows_wallet,
    }.items():
        out = out.replace(k, v)
    return out


def main() -> None:
    d = collect()
    html = render(d)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"dashboard: {OUT} | open={len(d['open'])} unreal={d['total_unreal']:+,.0f}")


if __name__ == "__main__":
    main()
