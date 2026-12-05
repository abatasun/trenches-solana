# -*- coding: utf-8 -*-
"""C3 — smoke test LIVE sampler shadow on-chain (BACA-SAJA, tanpa engine).

Membuktikan pipa nyata (RPC hop 4663 + cache decimals + anchor ETH/USD DS +
verdict dua lapis) jalan SEBELUM engine di-restart: ambil posisi terbuka dari
logs/regime_state/*.json (read-only), sampel harganya, cetak tabel.

Tidak menyentuh state/jurnal bot: hanya membaca state + menulis jsonl shadow
(logs/regime_onchain_shadow.jsonl — file BARU milik C3).

Pakai: python tools/c3_shadow_live.py [N]
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from regime import shadow_onchain as so            # noqa: E402
from regime.config import RegimeConfig             # noqa: E402


def open_positions(limit=5):
    out = []
    for p in sorted((ROOT / "logs" / "regime_state").glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:                                # noqa: BLE001
            continue
        pos = d.get("strategy_pos") or d.get("shadow_pos")
        if not pos or not d.get("pool_address"):
            continue
        bars = d.get("bars_4h") or []
        px_bar = None
        try:
            px_bar = float(bars[-1][4]) if bars else None
        except Exception:                                # noqa: BLE001
            px_bar = None
        out.append({"token": d.get("token") or p.stem, "symbol": d.get("symbol") or "?",
                    "pool": d.get("pool_address"), "px_api": px_bar,
                    "pos_px": pos.get("price"), "sl_px": pos.get("sl_px")})
        if len(out) >= limit:
            break
    return out


def main() -> int:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    items = open_positions(n)
    print(f"[C3] posisi terbuka ditemukan (sampel {len(items)}): "
          f"{[i['symbol'] for i in items]}")
    cfg = RegimeConfig()
    sh = so.build_default_sampler(cfg)
    print(f"[C3] sampler enabled={sh.enabled} budget={sh.budget_s:.0f}s "
          f"ttl={sh.ttl_s:.0f}s jsonl={sh.path}")
    t0 = time.time()
    for it in items:
        rec = sh.sample_now(it["token"], symbol=it["symbol"], pool=it["pool"],
                            px_api=it["px_api"], px_src="bar4h", ev_kind="SMOKE",
                            cycle=0)
        r = rec or {}
        print("-" * 78)
        print(f"  {it['symbol']:>10} | {it['token'][:16]} | pool {str(it['pool'])[:18]}…")
        print(f"    px_api(bar4h)  : {it['px_api']}   pos_px={it['pos_px']} sl={it['sl_px']}")
        print(f"    px_onchain     : {r.get('px_onchain')}  (kind={r.get('kind')} "
              f"quote={r.get('quote_kind')} anchor={r.get('anchor_eth_usd')})")
        print(f"    dev hard/usd   : {r.get('dev_onchain_pct')} / {r.get('dev_usd_pct')} "
              f"({r.get('dev_onchain_label')})")
        print(f"    dev vs API     : {r.get('dev_api_pct')}")
        print(f"    tick           : {r.get('tick')} dev={r.get('tick_dev_pct')} "
              f"ok={r.get('tick_ok')}")
        print(f"    block          : {r.get('block')} hash={str(r.get('block_hash'))[:18]}")
        print(f"    VERDICT        : {r.get('verdict')} {r.get('reasons') or ''}")
        if r.get("err"):
            print(f"    err            : {r['err']}")
        cols = sh.cols(str(it["token"])[:16])
        print(f"    kolom jurnal   : {cols}")
    print("-" * 78)
    print(f"[C3] selesai {time.time() - t0:.1f}s | stats={sh.stats}")
    if sh.last_error:
        print(f"[C3] last_error   : {sh.last_error}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
