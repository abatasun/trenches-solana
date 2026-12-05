"""Resolve master watchlist ke address VERIFIED via fomoscan API.

Masalah: FOMO CSV addresses (master_watchlist.csv) ternyata address
display/salah — GMGN kosong. fomoscan API resolve handle -> wallet
verified (Solana + EVM).

Script ini:
  1. Baca master_watchlist.csv (handle)
  2. Resolve tiap handle via fomoscan API
  3. Update address ke yang VERIFIED
  4. Cek apakah address sekarang aktif di GMGN (opsional)

Output: data/wallet/master_watchlist_verified.csv
"""
from __future__ import annotations

import csv
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MASTER = ROOT / "data" / "wallet" / "master_watchlist.csv"
OUT = ROOT / "data" / "wallet" / "master_watchlist_verified.csv"

API = "https://api.fomoscan.sh/v2/user/handle/{}"
KEY = os.environ.get("FOMOSCAN_API_KEY", "").strip()


def resolve_handle(handle: str) -> dict | None:
    if not KEY:
        return None
    if not handle:
        return None
    url = API.format(urllib.parse.quote(handle))
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {KEY}"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode())
    except Exception:
        return None


def main() -> int:
    if not KEY:
        print("❌ FOMOSCAN_API_KEY tidak diset. Set di .env")
        return 1
    if not MASTER.exists():
        print(f"❌ {MASTER} tidak ada")
        return 1

    with open(MASTER, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    resolved = 0
    no_resolve = 0
    out_rows = []
    for r in rows:
        handle = r.get("handle_x", "").strip()
        data = resolve_handle(handle)
        time.sleep(0.5)  # rate limit
        if data and data.get("solanaAddress"):
            resolved += 1
            out_rows.append({
                "name": r.get("name", ""),
                "handle": handle,
                "solana_address": data["solanaAddress"],
                "evm_address": data.get("evmAddress", ""),
                "clans": r.get("clans", ""),
                "pnl_all": r.get("pnl_all", ""),
                "trades": r.get("trades", ""),
            })
        else:
            no_resolve += 1
            out_rows.append({
                "name": r.get("name", ""), "handle": handle,
                "solana_address": "", "evm_address": "",
                "clans": r.get("clans", ""), "pnl_all": r.get("pnl_all", ""),
                "trades": r.get("trades", ""),
            })

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()) if out_rows else [])
        w.writeheader()
        w.writerows(out_rows)

    print(f"Resolved: {resolved} | Gagal: {no_resolve} | total {len(out_rows)}")
    print(f"Output: {OUT}")
    if resolved:
        print("\nContoh (5 pertama yg resolved):")
        shown = 0
        for r in out_rows:
            if r["solana_address"] and shown < 5:
                print(f"  {r['handle']:<18} {r['solana_address'][:20]}...")
                shown += 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
