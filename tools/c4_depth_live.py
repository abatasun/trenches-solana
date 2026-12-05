# -*- coding: utf-8 -*-
"""C4 — bukti LIVE kedalaman/impact pool: M1 (API) vs M2 (replay log `Swap`).

READ-ONLY. Tidak menyentuh state bot, tidak menulis jurnal, tidak broadcast.
Jalankan:  ..\\eth-usdc-base-bot\\.venv\\Scripts\\python.exe -X utf8 tools\\c4_depth_live.py

Logika ada di `src/regime/pool_depth.py` (satu sumber kebenaran, ada tesnya);
skrip ini hanya pengambil data + tabel + simpan bukti JSON.

Kolom:
  obs        = jumlah swap $300-$3.000 yang terukur (titik, bukan model)
  impact_obs = impact TERUKUR (%) median pada skala itu
  depth_m2   = kedalaman dari replay log (impact = n/(2*depth))
  ds_liq     = `liquidity.usd` DexScreener (M1, total dua sisi)
  gate%      = estimasi gate yang JALAN (fee 0,3% + usd/liq*100) utk $1.000
  rasio      = depth_m2 / (ds_liq/4)  (kalibrasi definisi; bukti: ~0,50)
  verdict    = SEPAKAT / SELISIH (dev>50%) / NO-LOG / ERR
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for p in (str(REPO), str(REPO / "src")):
    if p not in sys.path:
        sys.path.insert(0, p)
os.chdir(REPO)

from regime import impact, money, onchain_price as op, pool_depth, rpc as rpcmod, token_meta  # noqa: E402

SHADOW = REPO / "logs" / "regime_onchain_shadow.jsonl"
DS = "https://api.dexscreener.com/latest/dex/tokens/"
TARGET = "1000"
BAND = ("300", "3000")


def load_pools():
    """Sampel shadow -> satu baris terakhir per pool (dedupe)."""
    rows = []
    with open(SHADOW, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    best = {}
    for r in rows:
        if r.get("kind") in ("v3", "v4") and r.get("quote_kind") in ("eth", "usdg"):
            best[r["pool"].lower()] = r
    return list(best.values())


def ds_pick(token, quote_addr):
    """M1: pair DS baseToken==token (utamakan quoteToken cocok), $ liq terbesar."""
    try:
        req = urllib.request.Request(DS + token, headers={"User-Agent": "c4-depth/2.0"})
        with urllib.request.urlopen(req, timeout=12) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:                                       # noqa: BLE001
        return None, None, None, f"{type(e).__name__}"
    pairs = data.get("pairs") or []
    best, best_any = None, None
    for p in pairs:
        try:
            liq = money.D(p.get("liquidity", {}).get("usd") or 0)
        except Exception:                                        # noqa: BLE001
            continue
        if liq <= 0:
            continue
        if best_any is None or liq > best_any[0]:
            best_any = (liq, p)
        qt = (p.get("quoteToken") or {}).get("address", "").lower()
        if (p.get("baseToken") or {}).get("address", "").lower() != token or qt != quote_addr.lower():
            continue
        if best is None or liq > best[0]:
            best = (liq, p)
    pick = best or best_any
    if pick is None:
        return None, None, None, "tak ada pair ber-likuiditas"
    return pick[0], pick[1].get("pairAddress"), pick[1].get("priceUsd"), None


def main():
    cli = rpcmod.RpcClient.from_env(timeout=12.0)
    print(f"hops={cli.hop_count} chain={cli.chain_guard()}")
    pin = cli.pin()
    print(f"pin block={pin.block_number} | target ${TARGET} | band ${BAND[0]}-{BAND[1]}\n")
    out = {"ts": time.time(), "block": pin.block_number, "target_usd": TARGET,
           "band": list(BAND), "rows": []}

    print(f"{'pool':<20}{'kind':<5}{'log':>5}{'obs':>5} {'impact_obs%':>11} "
          f"{'depth_m2':>11} {'ds_liq':>11} {'ds_liq/4':>11} {'gate%':>7} {'rasio':>7}")
    for r in load_pools():
        pool, kind = r["pool"].lower(), r["kind"]
        token, qkind = r["token"].lower(), r["quote_kind"]
        d = {"pool": pool, "kind": kind, "token": token, "symbol": r.get("symbol"),
             "quote_kind": qkind, "px_api": r.get("px_api"), "anchor_eth_usd": r.get("anchor_eth_usd")}
        try:
            dec_quote = 6 if qkind == "usdg" else 18
            quote_addr = op.USDG if qkind == "usdg" else op.ZERO
            quote_usd = money.D(1) if qkind == "usdg" else money.D(r.get("anchor_eth_usd") or 0)
            base_is_c0 = (op.token0_of(pin, pool).lower() == token) if kind == "v3" \
                else (token == min(token, quote_addr, key=lambda x: int(x, 16)))
            d.update({"dec_quote": dec_quote, "quote_usd": str(quote_usd),
                      "base_is_c0": base_is_c0, "dec_base": token_meta.fetch_decimals(pin, token)})

            logs, span = pool_depth.fetch_swap_logs(cli, pool, kind, pin=pin)
            d["n_logs"], d["span"] = len(logs), span
            if not logs:
                d["verdict"] = "NO-LOG"
                print(f"{pool[:18]:<20}{kind:<5}{0:>5}{'-':>5} {'NO-LOG'}")
                out["rows"].append(d)
                continue

            dl = pool_depth.depth_from_logs(logs, kind, base_is_c0, dec_quote, quote_usd,
                                            target_usd=TARGET, band=BAND)
            liq_api, pair_addr, px_ds, err = ds_pick(token, quote_addr)
            rep = pool_depth.depth_report(liq_api, dl, target_usd=TARGET)
            d.update({"depth_api_usd": None if liq_api is None else str(liq_api),
                      "ds_pair": pair_addr, "ds_px_usd": px_ds, "ds_err": err,
                      "ds_liq_div4": None if rep["depth_api_model"] is None else str(rep["depth_api_model"]),
                      "depth_emp_usd": None if rep["depth_emp_usd"] is None else str(rep["depth_emp_usd"]),
                      "dev_pct": None if rep["dev_pct"] is None else str(rep["dev_pct"]),
                      "rasio_m2_m1": None if rep["rasio_m2_m1"] is None else str(rep["rasio_m2_m1"]),
                      "gate_pct_at_target": None if rep["gate_pct_at_target"] is None else str(rep["gate_pct_at_target"]),
                      "obs_impact_med_pct": None if rep["obs_impact_med_pct"] is None else str(rep["obs_impact_med_pct"]),
                      "obs_impact_at_target_pct": None if rep["obs_impact_at_target_pct"] is None else str(rep["obs_impact_at_target_pct"]),
                      "n_obs": rep["n_obs"], "n_points": rep["n_points"], "n_logs": len(logs)})
            if rep["depth_emp_usd"] is None:
                d["verdict"] = "NO-POINT"
            elif not rep["ok"]:
                d["verdict"] = "SELISIH"
            elif (rep["obs_impact_med_pct"] is not None and rep["gate_pct_at_target"] is not None
                  and rep["obs_impact_med_pct"] > rep["gate_pct_at_target"]):
                d["verdict"] = "OBS-DIATAS-GATE"
            else:
                d["verdict"] = "SEPAKAT"

            def f(x, w=3):
                return "-" if x is None else f"{float(x):.{w}e}" if w == 3 else f"{float(x):.{w}f}"
            print(f"{pool[:18]:<20}{kind:<5}{len(logs):>5}{rep['n_obs']:>5} "
                  f"{f(rep['obs_impact_med_pct']):>11} {f(rep['depth_emp_usd']):>11} "
                  f"{f(liq_api):>11} {f(rep['depth_api_model']):>11} "
                  f"{f(rep['gate_pct_at_target'], 2):>7} {f(rep['rasio_m2_m1']):>7}  {d['verdict']}")
        except Exception as e:                                   # noqa: BLE001
            d["verdict"] = f"ERR {type(e).__name__}: {e}"
            print(f"{pool[:18]:<20}{kind:<5} ERR {type(e).__name__}: {str(e)[:70]}")
        out["rows"].append(d)

    stamp = time.strftime("%Y%m%d_%H%M")
    path = REPO / "logs" / f"c4_depth_proof_{stamp}.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\nbukti mentah -> {path}")


if __name__ == "__main__":
    main()
