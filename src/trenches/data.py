"""Data adapters — satu-satunya modul yang boleh akses API eksternal.

Isolasi sumber data (aturan user): machine murni, gak pernah tahu soal HTTP.
Adapter ini mengubah respons API menjadi `MarketSnapshot`.

- GeckoTerminal: public API, gratis, tanpa key (sudah dites HTTP 200 + data real).
- Birdeye: butuh key (env `BIRDEYE_API_KEY`); tanpa key -> field holders/concentration None.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

# Load .env (BIRDEYE_API_KEY dll) — opsional, jangan crash kalau tidak ada
try:
    from dotenv import load_dotenv
    _ENV_PATH = Path(__file__).resolve().parent.parent.parent / ".env"
    load_dotenv(_ENV_PATH, override=False)
except Exception:  # pragma: no cover — dotenv optional
    pass

from .machine import MarketSnapshot
from .config import TrenchesConfig


class DataSourceError(RuntimeError):
    pass


class RateLimitError(DataSourceError):
    """HTTP 429 — rate limit, layak retry dengan backoff."""


def _http_json(url: str, timeout: int = 20, headers: Optional[dict] = None) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (trenches-playbook-bot)"})
    if headers:
        for k, v in headers.items():
            req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise RateLimitError(f"GET {url}: HTTP 429 (rate limit)") from e
        raise DataSourceError(f"GET {url}: HTTP {e.code}") from e
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise DataSourceError(f"GET {url}: {e}") from e


# ──────────────────────────────────────────────
# GeckoTerminal
# ──────────────────────────────────────────────
def gecko_trending_pools(cfg: TrenchesConfig, network: str = "solana", limit: int = 20) -> list[MarketSnapshot]:
    """Trending pools Solana -> snapshots (harga, volume h24, liquidity)."""
    url = f"{cfg.geckoterminal_base}/networks/{network}/trending_pools?page=1"
    payload = _http_json(url)
    out: list[MarketSnapshot] = []
    for pool in payload.get("data", [])[:limit]:
        a = pool.get("attributes", {})
        price = float(a.get("base_token_price_usd") or 0)
        liq = float(a.get("reserve_in_usd") or 0)
        vol = float((a.get("volume_usd") or {}).get("h24") or 0)
        # pool_created_at (ISO8601) -> epoch utk filter umur token
        created = a.get("pool_created_at") or ""
        ts = 0.0
        if created:
            try:
                ts = datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp()
            except ValueError:
                ts = 0.0
        if price <= 0 or liq <= 0:
            continue
        out.append(MarketSnapshot(ts=ts, price_usd=price, volume_usd=vol, liquidity_usd=liq))
    return out


def gecko_pool_snapshot(cfg: TrenchesConfig, pool_address: str, network: str = "solana") -> MarketSnapshot:
    """Snapshot satu pool tertentu (verification layer)."""
    url = f"{cfg.geckoterminal_base}/networks/{network}/pools/{pool_address}"
    payload = _http_json(url)
    pool = payload["data"]
    a = pool["attributes"]
    created = a.get("pool_created_at") or ""
    created_ts = None
    if created:
        try:
            from datetime import datetime
            created_ts = datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp()
        except Exception:
            created_ts = None
    return MarketSnapshot(
        ts=0.0,  # pemanggil mengisi ts (time of fetch)
        price_usd=float(a.get("base_token_price_usd") or 0),
        volume_usd=float((a.get("volume_usd") or {}).get("h24") or 0),
        liquidity_usd=float(a.get("reserve_in_usd") or 0),
        pool_created_ts=created_ts,
    )


def gecko_pool_token_address(cfg: TrenchesConfig, pool_address: str, network: str = "solana") -> Optional[str]:
    """Ambil base-token address dari sebuah pool (utk query Birdeye holder layer).

    GeckoTerminal pool resource menaruh base token di `relationships.base_token.data.id`
    (format 'solana_<addr>' -> strip prefix). None kalau tidak ditemukan.
    """
    url = f"{cfg.geckoterminal_base}/networks/{network}/pools/{pool_address}"
    payload = _http_json(url)
    try:
        rel = payload["data"]["relationships"]["base_token"]["data"]["id"]
        return rel.split("_", 1)[-1] if "_" in rel else rel
    except (KeyError, TypeError):
        return None


# ──────────────────────────────────────────────
# Birdeye (holder data — butuh API key)
# ──────────────────────────────────────────────
def _birdeye_key() -> Optional[str]:
    return os.environ.get("BIRDEYE_API_KEY") or None


def birdeye_token_overview(cfg: TrenchesConfig, token_address: str) -> MarketSnapshot:
    """Token overview + holder data dari Birdeye.

    Tanpa key -> DataSourceError. Holder fields opsional.
    """
    key = _birdeye_key()
    if not key:
        raise DataSourceError("BIRDEYE_API_KEY tidak diset — skip holder layer")
    url = f"{cfg.birdeye_base}/defi/token_overview?address={urllib.parse.quote(token_address)}"
    payload = _http_json(url, headers={"X-API-KEY": key, "accept": "application/json"})
    d = payload.get("data") or {}
    return MarketSnapshot(
        ts=0.0,
        price_usd=float(d.get("price") or 0),
        volume_usd=float(d.get("volume24h") or 0),
        liquidity_usd=float(d.get("liquidity") or 0),
        holders=int(d.get("holder") or 0),
        top10_concentration=float(d.get("top10HolderPercent") or 0) if d.get("top10HolderPercent") else None,
    )


def birdeye_token_holders(cfg: TrenchesConfig, token_address: str, limit: int = 10) -> list[dict]:
    """Top holders (list dict, utk inspeksi owner wallet).

    Endpoint: /defi/v3/token/holder (mode=wallet). Tiap item punya
    amount/amount_usd (TANPA field percent per holder — konsentrasi
    dihitung via birdeye_top10_concentration).
    """
    key = _birdeye_key()
    if not key:
        raise DataSourceError("BIRDEYE_API_KEY tidak diset — skip holder layer")
    url = (f"{cfg.birdeye_base}/defi/v3/token/holder"
           f"?address={urllib.parse.quote(token_address)}&limit={limit}&mode=wallet")
    payload = _http_json(url, headers={"X-API-KEY": key, "x-chain": "solana",
                                       "accept": "application/json"})
    data = payload.get("data", {}) or {}
    items = data.get("items", []) or []
    return [{
        "address": it.get("owner") or "",
        "amount": float(it.get("amount") or 0),
        "amount_usd": float(it.get("amount_usd") or 0),
    } for it in items]


def birdeye_top10_concentration(cfg: TrenchesConfig, token_address: str) -> float | None:
    """Top-10 holder concentration (%). API langsung kembalikan top10_hold_percent.

    None kalau data tidak tersedia (gate dilewati).
    """
    key = _birdeye_key()
    if not key:
        return None
    url = (f"{cfg.birdeye_base}/defi/v3/token/holder"
           f"?address={urllib.parse.quote(token_address)}&limit=10&mode=wallet")
    payload = _http_json(url, headers={"X-API-KEY": key, "x-chain": "solana",
                                       "accept": "application/json"})
    data = payload.get("data", {}) or {}
    v = data.get("top10_hold_percent") or data.get("top10HoldPercent")
    return float(v) if v is not None else None