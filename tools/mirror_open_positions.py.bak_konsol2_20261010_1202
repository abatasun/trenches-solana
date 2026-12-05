# -*- coding: utf-8 -*-
"""Posisi OPEN mirror — live PnL per token (K71j)."""
import csv, json, os, time, urllib.request

ROOT = r"C:/Users/akunp/.cursor/projects/empty-window/trenches-playbook-bot"
capital = 1000.0

# 1. Kumpulkan posisi dari journal (FIFO per wallet+token)
rows = list(csv.DictReader(open(os.path.join(ROOT, "logs", "follower_journal.csv"),
                                encoding="utf-8-sig", errors="ignore")))
rows.sort(key=lambda r: float(r["ts"]))
open_pos = {}  # (wallet_tag, token) -> [qty_open, entry_px_avg, symbol]
for r in rows:
    key = (r.get("wallet_tag") or r["wallet"][:12], r["token"])
    if r["event_kind"] == "BUY":
        d = open_pos.setdefault(key, [0, 0.0, r["symbol"]])
        d[0] += 1
        d[1] = float(r["price"])  # px terakhir utk entry
    elif r["event_kind"] == "SELL" and key in open_pos:
        d = open_pos[key]
        d[0] -= 1
        if d[0] <= 0:
            del open_pos[key]

# 2. Live px + PnL
print(f"{'SYMBOL':<14} {'WALLET':<16} {'ENTRY':>11} {'LIVE':>11} {'PnL%':>8} {'PnL$':>10}")
print("-" * 78)
tot = 0
shown = 0
for (tag, token), (n, entry, sym) in sorted(open_pos.items(), key=lambda x: x[1][2]):
    if shown >= 20:
        break
    px = None
    try:
        req = urllib.request.Request(f"https://api.dexscreener.com/latest/dex/tokens/{token}",
                                     headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
        dd = json.loads(urllib.request.urlopen(req, timeout=5).read())
        pairs = dd.get("pairs") or []
        if pairs:
            best = max(pairs, key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0))
            px = float(best["priceUsd"])
    except Exception:
        pass
    if px is None:
        continue
    oc = (px / entry - 1) * 100
    pnl = capital * n * oc / 100
    tot += pnl
    shown += 1
    print(f"{sym[:13]:<14} {tag[:15]:<16} {entry:>11.6g} {px:>11.6g} {oc:>+8.1f} {pnl:>+10,.0f}")

print("-" * 78)
print(f"{'OPEN TOTAL':<40} {'posisi':>14} {'PnL$':>10}")
print(f"{'':<40} {shown:>14} {tot:>+10,.0f}")
