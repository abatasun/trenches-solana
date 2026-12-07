# -*- coding: utf-8 -*-
"""SHADOW-FRESHPUMP (K242, 07/12) — pengukuran profil 'fresh pump + retrace' SOL.
LOG-ONLY, NOL GATE (pola shadow_vr_entry.py K137).

Latar: preregister_k242_freshpump_retrace_0712.md — bedah 139 token radar SOL
(85% noise; 1/139 entry-able). Hipotesis: filter 5 syarat (umur 6-72j, pump24h
>=300%, h6<0, liq>=50k, non-mayor) menyeleksi profil entry-able yang lebih baik.

Kontrak keselamatan:
  * TIDAK mengubah keputusan trading — hanya append JSON. Fail-open total.
  * DexScreener fetch dipacing 10 mnt/token; error ditelan.
  * Dedupe: 1 baris per (token16, jam).
  * Rollback: config.shadow_freshpump_enabled=False + restart (1 flag).
"""
from __future__ import annotations

import json
import time
import urllib.request
import ssl
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_freshpump.jsonl"

SEEN: set = set()
SEEN_MAX = 4096
_LAST_FETCH: dict = {}          # token -> ts fetch terakhir (pacing 10 mnt)
FETCH_GAP_S = 600.0

_CTX = ssl.create_default_context()
try:
    _CTX.check_hostname = False
    _CTX.verify_mode = ssl.CERT_NONE
except Exception:
    pass

# Ambang profil — MIRIP KONFIG DI PREREG (dikunci 07/12, jangan ubah tanpa prereg baru)
AGE_MIN_H = 6.0
AGE_MAX_H = 72.0
PUMP24_MIN = 300.0
LIQ_MIN_USD = 50_000.0
_MAYOR_PREFIX = ("so1111",)     # native SOL
_MAYOR_SYM = ("SOL", "WBTC", "USDC", "USDT", "USDG", "JUPSOL", "MSOL", "BTC", "ETH")


def _ds_token(addr: str):
    """DexScreener token endpoint (keyless). Return dict pair terbaik | None."""
    try:
        url = f"https://api.dexscreener.com/latest/dex/tokens/{addr}"
        req = urllib.request.Request(url, headers={"User-Agent": "regime-shadow-k242"})
        d = json.loads(urllib.request.urlopen(req, timeout=15, context=_CTX).read())
        pairs = d.get("pairs") or []
        if not pairs:
            return None
        return max(pairs, key=lambda p: (p.get("liquidity") or {}).get("usd") or 0)
    except Exception:
        return None


def observe_candidate(token: str, symbol: str, age_h: float | None,
                      pool: str | None = None) -> dict | None:
    """Panggil saat kandidat baru masuk radar & tiap fast-lane scan. Fail-open."""
    try:
        if not str(token).startswith(("So1", "so1", "wjtf",)) and len(token) < 30:
            # alamat SOL base58 32-44 char; selain itu skip (RH instance tak memanggil ini)
            pass
        now = time.time()
        key = (str(token)[:16], int(now // 3600))
        if key in SEEN:
            return None
        if len(SEEN) >= SEEN_MAX:
            SEEN.clear()
        # pacing fetch per token 10 mnt
        last = _LAST_FETCH.get(token)
        if last is not None and now - last < FETCH_GAP_S:
            return None
        _LAST_FETCH[token] = now

        p = _ds_token(str(token))
        if p is None:
            return None
        liq = float(((p.get("liquidity") or {}).get("usd")) or 0)
        mc = float(p.get("marketCap") or 0)
        px = float(p.get("priceUsd") or 0)
        pc = p.get("priceChange") or {}

        def _f(x):
            try:
                return float(x)
            except Exception:
                return None

        pump24 = _f(pc.get("h24"))
        r6 = _f(pc.get("h6"))
        sym = str(symbol or (p.get("baseToken") or {}).get("symbol") or "")[:12]
        if sym.upper().lstrip() in _MAYOR_SYM or str(token).lower().startswith(_MAYOR_PREFIX):
            return None

        age = float(age_h) if age_h is not None else None
        ok = (
            age is not None and AGE_MIN_H <= age <= AGE_MAX_H
            and pump24 is not None and pump24 >= PUMP24_MIN
            and r6 is not None and r6 < 0
            and liq >= LIQ_MIN_USD
        )
        # selalu catat profile-check untuk token yang lolos; yang gagal tidak menulis
        if not ok:
            return None

        SEEN.add(key)
        row = {
            "ts": now, "iso": time.strftime("%d/%m %H:%M:%S"),
            "token16": str(token)[:16], "symbol": sym,
            "age_h": round(age, 2) if age is not None else None,
            "pump24h_pct": pump24, "retrace6h_pct": r6,
            "liq_usd": liq, "mcap_usd": mc, "px": px,
            "pool": str(pool or (p.get("pairAddress") or ""))[:40],
        }
        PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row
    except Exception:
        return None
