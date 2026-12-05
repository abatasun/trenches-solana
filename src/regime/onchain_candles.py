# -*- coding: utf-8 -*-
"""onchain_candles.py — candle OHLCV 4h dari Swap logs on-chain (fallback bar ke-3).

Konteks: K171 (14/11) — mayoritas tombstone = FALSE-PRUNE (4/5 sample pool
hidup, candle GMGN fresh) sedangkan fetch data (Gecko 429/kline gagal) yang
mati. Modul ini menambah sumber bar on-chain SEBELUM fallback 'prev':

urutan bar di engine.fetch_token_state:
  gecko → gecko_ds → gmgn → [BARU: onchain] → prev → None

Desain (pola sampler live shadow_onchain.py, terbukti 3.155 row):
- BACA-SAJIAH, fail-open: semua error → return [] (engine lanjut ke 'prev').
- Budget ketat: 1x fetch_swap_logs per call dengan span bertahap menurun
  (pola pool_depth.fetch_swap_logs) — JANGAN pernah span besar via hop publik
  (bukti 14/11: 3 span besar → 5 hop cooldown massal).
- v4: address = PoolManager + topics[1] = poolId (32B); v3: address = pair.
- Harga USD per swap: (quote/base dari amount ratio) × harga USD quote
  via DexScreener (1 call, TTL cache 15 mnt).
- Konversi ke bar [ts, o, h, l, c, vol] — vol = USD notional per bucket.
- blockTimestamp log v4/v3 = detik UTC (block header tersertifikasi).
- Block time 4663 empiris 0,104s (2842 sampel shadow) → window 600+3000 block
  hanya meliputi ±5 menit terakhir = 1-2 candle 4h TERBARU (partial). Itu
  cukup: engine butuh bar fresh utk stale-check, history tetap dari prev bars.
- Merge dengan prev bars dilakukan DI ENGINE (bar on-chain menimpa bar 4h
  yang sama timestamp-nya, sisanya dari prev) — modul ini murni menghasilkan.

Bukan pengganti K43 unit-sanity: bar yang dihasilkan tetap melewati cek
ratio live-px di engine (ratio >50x / <0.02x → blok).
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from collections import defaultdict

BUCKET_S = 4 * 3600          # resolusi bar sama dgn gecko/gmgn (4h)
MAX_SPAN_FIRST = 600         # span pertama kecil (anti cooldown massal)
MAX_SPAN_SECOND = 3000       # window kedua utk history 4h penuh (±8 bucket)
MAX_BARS = 100
DS_TTL_S = 900.0             # anchor USD cache 15 menit

_ds_cache: dict = {"px": None, "ts": 0.0, "addr": ""}
_ZERO_ADDR = "0x0000000000000000000000000000000000000000"


def _ds_quote_usd(quote_addr: str) -> float | None:
    """Harga USD token quote (stable/wnative) via DexScreener, TTL cache."""
    now = time.time()
    if (_ds_cache["px"] is not None and _ds_cache["addr"] == quote_addr
            and now - _ds_cache["ts"] <= DS_TTL_S):
        return _ds_cache["px"]
    try:
        url = f"https://api.dexscreener.com/latest/dex/tokens/{quote_addr}"
        req = urllib.request.Request(url, headers={"User-Agent": "regime-bot"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            d = json.loads(resp.read().decode("utf-8"))
        pairs = (d.get("pairs") or [])
        px = None
        best_liq = -1.0
        for p in pairs:
            try:
                liq = float((p.get("liquidity") or {}).get("usd") or 0)
                cand = float(((p.get("priceUsd")) or 0))
                if cand > 0 and liq > best_liq:
                    px, best_liq = cand, liq
            except (TypeError, ValueError):
                continue
        if px and px > 0:
            _ds_cache.update(px=px, ts=now, addr=quote_addr)
            return px
    except Exception:                                        # noqa: BLE001
        pass
    return None


def _swap_usd_points(client, pool: str, kind: str, latest_block: int,
                     quote_addr: str, dec_base: int,
                     dec_quote: int, quote_usd: float | None,
                     base_is_c0_flag: bool):
    """Return list (ts, price_usd, usd_notional) dari Swap logs, fail-open."""
    if not quote_usd or quote_usd <= 0:
        return []
    from . import impact as IMP
    points: list = []
    seen: set = set()
    for span in (MAX_SPAN_SECOND, MAX_SPAN_FIRST):  # besar dulu (600 ⊂ 3000)
        try:
            logs, used = _fetch_logs(client, pool, kind, span, latest_block)
        except Exception:                                    # noqa: BLE001
            continue
        for lg in logs or []:
            h = (lg.get("transactionHash") or "") + str(lg.get("logIndex"))
            if h in seen:
                continue
            seen.add(h)
            try:
                sw = (IMP.decode_swap_v4(lg) if kind == "v4"
                      else IMP.decode_swap_v3(lg))
            except Exception:                                # noqa: BLE001
                continue
            a0, a1 = abs(float(sw.get("amount0") or 0)), abs(float(sw.get("amount1") or 0))
            ts = _log_ts(lg)
            if ts <= 0:
                continue
            # orientasi: base = token0 → price = amount1/amount0 (quote/base)
            #             base = token1 → price = amount0/amount1
            base_is_c0 = bool(base_is_c0_flag)
            amt_base = a0 if base_is_c0 else a1
            amt_quote = a1 if base_is_c0 else a0
            if amt_base <= 0 or amt_quote <= 0:
                continue
            px_q = amt_quote / (amt_base / (10 ** dec_base)) / (10 ** dec_quote)
            if px_q <= 0:
                continue
            px_usd = px_q * quote_usd
            usd_notional = (amt_quote / (10 ** dec_quote)) * quote_usd
            points.append((ts, px_usd, usd_notional))
        if len(points) >= 60:                                # cukup utk 4h bars
            break
    return points


def _fetch_logs(client, pool: str, kind: str, span: int, latest: int):
    from .pool_depth import fetch_swap_logs
    from .rpc import PinnedView
    # pin dari client (dict {hash, number} valid) — SATU pin per window
    view = client.pin()
    return fetch_swap_logs(client, pool, kind, span_blocks=span, pin=view)


def _log_ts(lg) -> int:
    """blockTimestamp hex dari eth_getLogs → detik UTC; 0 = buang row."""
    v = lg.get("blockTimestamp")
    if v is None:
        return 0
    try:
        return int(v, 16) if isinstance(v, str) else int(v)
    except (TypeError, ValueError):
        return 0


def _base_is_token0(lg, base_token: str):
    """Swap v4: token mint di data? Tidak — pakai address filter log: topik
    tidak membawa token. Caller WAJIB kasih mapping pool→(t0,t1); di sini
    bila lg punya 'address'==PoolManager (v4) tak bisa ditentu per-log →
    caller menandai base_is_c0 eksplisit via kwarg. Default None = buang."""
    return lg.get("_base_is_c0") if isinstance(lg, dict) else None


def build_bars(points: list, bucket_s: int = BUCKET_S) -> list:
    """Agregasi (ts, px, usd) → bar [ts, o, h, l, c, vol] 4h, sorted."""
    if not points:
        return []
    buckets: dict = defaultdict(list)
    for ts, px, usd in points:
        b = int(ts // bucket_s) * bucket_s
        buckets[b].append((px, usd))
    bars = []
    for b in sorted(buckets):
        pxs = [p for p, _ in buckets[b]]
        vol = sum(u for _, u in buckets[b])
        bars.append([b, pxs[0], max(pxs), min(pxs), pxs[-1], round(vol, 2)])
    return bars[-MAX_BARS:]


def onchain_bars(client, pool: str, kind: str, base_token: str,
                 quote_addr: str, dec_base: int, dec_quote: int,
                 latest_block: int, base_is_c0: bool) -> list:
    """API utama: bar 4h [ts,o,h,l,c,vol] dari Swap logs — fail-open []."""
    try:
        # quote USD: stable langsung via DexScreener; native (ZERO) → anchor WETH
        if str(quote_addr).lower() == _ZERO_ADDR:
            from .onchain_price import WETH
            quote_usd = _ds_quote_usd(WETH)
        else:
            quote_usd = _ds_quote_usd(quote_addr)
        if not quote_usd:
            return []
        points = _swap_usd_points(client, pool, kind, latest_block,
                                  quote_addr, dec_base,
                                  dec_quote, quote_usd, base_is_c0)
        if not points:
            return []
        return build_bars(points)
    except Exception:                                        # noqa: BLE001
        return []
