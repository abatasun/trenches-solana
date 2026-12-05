# -*- coding: utf-8 -*-
"""K48 — Krystal Cloud API client (read-only data source).

Recon 08/09: cloud-api.krystal.app, Swagger publik, header `KC-APIKey`
(NOT x-api-key — 401 sampai docs dibedah: curl contoh di homepage
`-H "KC-APIKey: ***"`). Robinhood chain id 4663 DIDUKUNG. Data pools:
APR 1h/24h/7d/30d, volume, fee, TVL, incentives — pelengkap Gecko yang
tidak punya fee/APR breakdown.

Fail-open: semua error → None (caller fallback ke jalur RPC lama).
Key: env KRYSTAL_API_KEY (.env, gitignored) — pola BIRDEYE_API_KEY.
"""
from __future__ import annotations

import json
import os
import urllib.request

BASE = "https://cloud-api.krystal.app/v1"
CHAIN_ROBINHOOD = 4663
CHAIN_BASE = 8453


def _load_key() -> str | None:
    """Env dulu, lalu .env di ROOT repo (pola regime/engine.py BIRDEYE)."""
    key = os.environ.get("KRYSTAL_API_KEY")
    if key:
        return key
    try:
        from pathlib import Path
        envp = Path(__file__).resolve().parents[2] / ".env"
        if envp.exists():
            for line in envp.read_text(encoding="utf-8").splitlines():
                if line.startswith("KRYSTAL_API_KEY="):
                    return line.split("=", 1)[1].strip() or None
    except Exception:
        pass
    return None


def krystal_get(path: str, params: dict | None = None, timeout: int = 20):
    """GET ke Krystal Cloud API. Return dict/list atau None (fail-open).

    params value non-string otomatis di-quote (chainId, limit, dll).
    """
    key = _load_key()
    if not key:
        return None
    qs = ""
    if params:
        from urllib.parse import urlencode
        qs = "?" + urlencode({k: str(v) for k, v in params.items()})
    url = f"{BASE}{path}{qs}"
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0",
        "Accept": "application/json",
        "KC-APIKey": key,
    })
    try:
        body = urllib.request.urlopen(req, timeout=timeout).read()
        return json.loads(body)
    except Exception:
        return None


def fetch_pools(chain_id: int = CHAIN_ROBINHOOD, limit: int = 100,
                sort_by: int = 1, min_tvl: float | None = None):
    """List pool dgn APR stats. sortBy: 0=APR 1=TVL 2=Vol24h 3=Fee.

    Return list[dict] (boleh kosong) atau None kalau API gagal.
    """
    params = {"chainId": chain_id, "sortBy": sort_by, "limit": limit}
    if min_tvl:
        params["minTvl"] = min_tvl
    d = krystal_get("/pools", params)
    if d is None:
        return None
    return d if isinstance(d, list) else (d.get("pools") or d.get("data") or [])


def pool_metrics(pool: dict) -> dict:
    """Normalisasi satu pool Krystal → metrik LP bot.

    {pair, pool_address, fee_tier, tvl_usd, vol24h, fee24h, apr1h/24h/7d/30d}
    """
    t0 = ((pool.get("token0") or {}).get("token") or {}).get("symbol", "?")
    t1 = ((pool.get("token1") or {}).get("token") or {}).get("symbol", "?")
    s1 = pool.get("stats1h") or {}
    s24 = pool.get("stats24h") or {}
    s7 = pool.get("stats7d") or {}
    s30 = pool.get("stats30d") or {}
    return {
        "pair": f"{t0}/{t1}",
        "pool_address": (pool.get("poolAddress") or "").lower(),
        "fee_tier": float(pool.get("feeTier") or 0) / 1e4,
        "tvl_usd": float(pool.get("tvl") or 0),
        "vol24h": float(s24.get("volume") or 0),
        "fee24h": float(s24.get("fee") or 0),
        "apr1h": float(s1.get("apr") or 0),
        "apr24h": float(s24.get("apr") or 0),
        "apr7d": float(s7.get("apr") or 0),
        "apr30d": float(s30.get("apr") or 0),
    }
