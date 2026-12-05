# -*- coding: utf-8 -*-
"""tools/gt_flow_recent.py — K185b (16/11): cache agregat GT flow terakhir.

Latar: DexScreener tak punya window m15 (verifikasi 16/11, docs + 32 sampel
lintas chain) → aturan flip FF1/FF3 (netbuy→net-sell, tweet @magersih poin 4)
butuh sumber buy/sell dari GT /trades (K155, USD-weighted — lebih jujur dari
tx-count DS, kasus VOLT).

Masalah: sweep K155 hanya jalan saat ENTRY BARU (max 1 entry muda per cycle),
jadi posisi open lama tidak punya data GT segar. K185b: cron terpisah menulis
cache agregat flow GT untuk posisi open AKTIF ke logs/gt_flow_cache.jsonl
(1 baris per token per run, ts dideduplikasi konsumen).

Pemanggil: cron script-only (no_agent), pacing GT mengikuti _gt_wait_pacing
(K155) → aman rate-limit. Nol efek keputusan: engine membaca cache
(shadow_ind_exit._gt_flow_from_cache) — pola sm_exit cache K184.

Rollback: hapus cron + file ini. Flag engine: config.shadow_gt_flow_enabled.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(r"D:\bots\trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime import shadow_bs_fetch as sbf  # noqa: E402

CACHE = ROOT / "logs" / "gt_flow_cache.jsonl"
STALE_S = 2 * 3600.0          # posisi tanpa snapshot >2 jam dianggap tidak aktif
MAX_TOKENS_PER_RUN = 12       # batas call GT per run (pacing 10-12s → ~2 menit)
TOKENS_REQUIRING_GT = 8       # chain 4663 (robinhood)


def _open_positions_from_state(max_age_s: float = STALE_S) -> list[dict]:
    """Posisi open dari logs/regime_state/*.json — pola _k100_open_position_universe
    engine: `strategy_pos` truthy = open (dict asdict(OpenPosition), TANPA field
    status); shadow_pos TIDAK dihitung (jalur exit shadow terpisah).

    State engine ditulis tiap cycle; file yang lebih tua dari max_age_s dianggap
    mati (engine down / pool mati) → tidak di-fetch (hemat kuota GT).
    """
    out = []
    now = time.time()
    sdir = ROOT / "logs" / "regime_state"
    try:
        files = sorted(sdir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return out
    for f in files:
        if now - f.stat().st_mtime > max_age_s:
            break                      # sisanya lebih tua lagi (urut mtime desc)
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(d, dict) or not d.get("strategy_pos"):
            continue                   # shadow_pos sengaja di-skip (pola K100)
        tok = f.stem                    # full address = nama file
        out.append({"token_full": tok,
                    "token16": tok[:16],
                    "symbol": str(d.get("symbol") or tok[:8]),
                    "regime": str(d.get("strategy_regime") or "")})
    return out


def main() -> int:
    positions = _open_positions_from_state()
    if not positions:
        print("")                       # senyap: tak ada posisi open
        return 0
    targets = positions[:MAX_TOKENS_PER_RUN]
    rows = []
    for p in targets:
        agg = sbf._fetch_gt_volratio(p["token_full"]) or {}
        row = {"ts": round(time.time(), 1),
               "token16": p["token16"],
               "token_full": p["token_full"],
               "symbol": p["symbol"],
               "regime": p["regime"]}
        row.update(agg)                 # vr_usd_/vbuy_/vsell_ m5/m15/h1 + gt_trades_n
        rows.append(row)
    if not rows:
        print("")
        return 0
    with open(CACHE, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=True) + "\n")
    # stdout ringkas (cron deliver=local; kosong saat tak ada posisi)
    print("gt_flow_cache: %d posisi (%s)" % (
        len(rows), ", ".join(r["symbol"] for r in rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
