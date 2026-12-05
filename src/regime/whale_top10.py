# -*- coding: utf-8 -*-
"""whale_top10.py — K212 (30/11): Fase-3 plan operator — deteksi whale top-10
holder (log-only shadow) sebagai fondasi tiered dynamic SL di masa depan.

REUSE: `gmgn_security` (top10_holder_rate) — nol API baru. Cache SENDIRI TTL 6j
(BUKAN cache K84 24j): fetch MAKSIMAL sekali per 6j per token; cycle dgn cache
masih segar = SKIP total (tanpa fetch, tanpa baris — anti spam delta=0 stale,
pelajaran K209). Umur snapshot (`top10_age_s`) dicatat di SETIAP baris.
Baseline pembanding = nilai fetch SEBELUMNYA (disimpan walau sudah tua).
Fetch gagal → top10_new=None (jujur kosong, fail-open, cache tak diubah).

SINYAL (hipotesis, BUKAN keputusan):
  * whale_exit      : top10 turun >= 5pp antar snapshot → distribusi
  * accumulation    : top10 naik  >= 5pp antar snapshot → akumulasi
NOL gate. Rollback: whale_top10_enabled=False + restart (1 flag).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_whale_top10.jsonl"

CACHE_TTL_S = 6 * 3600.0        # umur maks snapshot top10 (lebih segar dr K84 24j)
DELTA_EXIT_PP = -5.0            # pp: whale exit bila delta <= ini
DELTA_ACCUM_PP = 5.0            # pp: accumulation bila delta >= ini

_CACHE: dict = {}  # token16 -> {"ts", "top10", "age"}  (age = umur snapshot terlihat)


def reset() -> None:
    """Reset cache (dipakai test)."""
    _CACHE.clear()


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


# [K216 01/12] Fallback sumber top10 (lane SOLANA saja; RH tak tersentuh):
#   gmgn → Birdeye token_overview (key .env, kuota HTTP400 = cooldown 30m)
#        → Solana RPC getTokenLargestAccounts+getTokenSupply (K216_SOL_RPC_URL
#          di .env; 2 POST per 6 jam per token; v1 TANPA filter LP — delta
#          antar snapshot tetap konsisten, level absolut bisa beda dari GMGN,
#          ditandai jujur di row: top10_src + top10_lp_filtered).
# Semua fail-open: fallback gagal → top10_new=None (jujur kosong).
BE_COOLDOWN_S = 30 * 60.0        # jangan spam Birdeye saat kuota habis
RPC_COOLDOWN_S = 5 * 60.0        # jangan spam RPC saat error
_K216_STATE = {"be_fail_ts": 0.0, "rpc_fail_ts": 0.0}


def _env_line(prefix: str) -> str | None:
    """Baca satu variabel dari ROOT/.env (pola _fetch_holders engine)."""
    try:
        for line in open(ROOT / ".env", encoding="utf-8", errors="ignore"):
            if line.startswith(prefix):
                v = line.split("=", 1)[1].strip()
                return v or None
    except Exception:
        pass
    return None


def _be_top10(full_addr: str) -> float | None:
    """[K216] Birdeye token_overview → top10HolderPercent (dinormalisasi 0-1).

    HTTP 400 + success:false 'Compute units usage limit exceeded' = kuota
    habis (pelajaran tercatat di skill) → cooldown BE_COOLDOWN_S, bukan spam.
    BE kadang kirim skala 0-100 → heuristik >1.5 dibagi 100.
    """
    import json as _json
    import urllib.parse as _up
    import urllib.request as _u
    now = time.time()
    if now - _K216_STATE["be_fail_ts"] < BE_COOLDOWN_S:
        return None
    try:
        key = _env_line("BIRDEYE_API_KEY=")
        if not key:
            return None
        url = (f"https://public-api.birdeye.so/defi/token_overview?"
               f"address={_up.quote(str(full_addr))}")
        req = _u.Request(url, headers={"X-API-KEY": key, "x-chain": "solana",
                                       "accept": "application/json"})
        d = _json.loads(_u.urlopen(req, timeout=15).read())
        if d.get("success") is False:
            _K216_STATE["be_fail_ts"] = now
            return None
        v = (d.get("data") or {}).get("top10HolderPercent")
        v = float(v) if v is not None else None
        if v is not None and v > 1.5:
            v = v / 100.0
        if v is None:
            _K216_STATE["be_fail_ts"] = now  # data kosong → cooldown juga
        return v
    except Exception:
        _K216_STATE["be_fail_ts"] = now
        return None


def _rpc_top10(full_addr: str) -> float | None:
    """[K216] Solana RPC: fraksi top-10 largest accounts / total supply.

    2 POST per pemanggilan; dipanggil maks 1x per 6 jam per token (cache K212)
    → beban ~2 call/6j/token, nol vendor berbayar baru. v1 tanpa filter LP:
    bila suatu saat terbukti pool mendominasi top-10 (lihat row top1 share),
    tinggal tambah getMultipleAccounts(jsonParsed) + denylist authority.
    """
    import json as _json
    import urllib.request as _u
    now = time.time()
    if now - _K216_STATE["rpc_fail_ts"] < RPC_COOLDOWN_S:
        return None
    url = _env_line("K216_SOL_RPC_URL=")
    if not url:
        return None
    try:
        def _rpc(method, params):
            body = _json.dumps({"jsonrpc": "2.0", "id": 1,
                                "method": method, "params": params}).encode()
            req = _u.Request(url, data=body,
                             headers={"Content-Type": "application/json"})
            return _json.loads(_u.urlopen(req, timeout=15).read())
        r1 = _rpc("getTokenLargestAccounts",
                  [str(full_addr), {"commitment": "confirmed"}])
        vals = ((r1.get("result") or {}).get("value") or [])[:10]
        if not vals:
            _K216_STATE["rpc_fail_ts"] = now
            return None
        r2 = _rpc("getTokenSupply", [str(full_addr)])
        sup = (((r2.get("result") or {}).get("value") or {}).get("uiAmount"))
        sup = float(sup) if sup else None
        if not sup or sup <= 0:
            _K216_STATE["rpc_fail_ts"] = now
            return None
        tot = sum(float(v.get("uiAmount") or 0.0) for v in vals)
        return (tot / sup) if tot > 0 else None
    except Exception:
        _K216_STATE["rpc_fail_ts"] = now
        return None


def _write(row: dict) -> None:
    try:
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, separators=(",", ":")) + "\n")
    except Exception:
        pass


def observe_top10(cfg, token16: str, symbol: str, regime: str,
                  token_full: str | None, chain: str,
                  open_frac: float = 1.0, mfe_pct=None) -> dict | None:
    """Snapshot top10 + delta vs fetch sebelumnya. Log-only, fail-open.

    Cache segar (< TTL) → return None tanpa fetch & tanpa baris (skip total).
    """
    try:
        if not getattr(cfg, "whale_top10_enabled", False):
            return None
        if not token_full:
            return None
        now = time.time()
        rec = _CACHE.get(str(token16))
        top10_old = None
        if rec:
            top10_old = _f(rec.get("top10"))  # baseline walau sudah tua
            if (now - float(rec.get("ts") or 0)) < CACHE_TTL_S:
                return None  # cache segar → skip total (anti stale-spam)
        # [K216 01/12] Rantai fallback: gmgn → Birdeye → Solana RPC (SOL saja).
        # Semua fail-open; sumber yang menang dicatat jujur di row (top10_src).
        top10_new = None
        fetched = False
        top10_src = None
        try:
            from trenches.gmgn import gmgn_security
            sec = gmgn_security(token_full, chain=chain)
            if sec is not None and sec.top10_holder_rate is not None:
                top10_new = _f(sec.top10_holder_rate)
                fetched = True
                top10_src = "gmgn"
        except Exception:
            top10_new = None
        _is_sol = str(chain or "").lower().startswith("sol")
        if not fetched and _is_sol:
            _be = _be_top10(token_full)
            if _be is not None:
                top10_new, fetched, top10_src = _be, True, "be"
        if not fetched and _is_sol:
            _rpc = _rpc_top10(token_full)
            if _rpc is not None:
                top10_new, fetched, top10_src = _rpc, True, "rpc"
        if fetched and top10_new is not None:
            # [K214 30/11] simpan juga delta + whale_exit agar modul shadow
            # lain (adaptive_exit_shadow) bisa baca sinyal whale tanpa
            # duplikasi state. Key ekstra = additif, aman utk K212.
            _d = (round((top10_new - top10_old) * 100, 2)
                  if top10_old is not None else None)
            _CACHE[str(token16)] = {"ts": now, "top10": top10_new, "age": 0.0,
                                    "delta": _d,
                                    "src": top10_src,
                                    "whale_exit": bool(_d is not None
                                                       and _d <= DELTA_EXIT_PP)}
        row = {
            "ts": round(now, 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "event": "top10",
            "token16": str(token16),
            "symbol": str(symbol),
            "regime": str(regime),
            "top10_old": (round(top10_old, 4) if top10_old is not None else None),
            "top10_new": (round(top10_new, 4) if top10_new is not None else None),
            "top10_delta": (round((top10_new - top10_old) * 100, 2)
                            if (top10_new is not None and top10_old is not None) else None),
            "top10_age_s": (0.0 if fetched else None),
            "top10_src": top10_src,
            "open_frac": _f(open_frac),
            "mfe_pct": _f(mfe_pct),
        }
        d = row["top10_delta"]
        row["whale_exit"] = bool(d is not None and d <= DELTA_EXIT_PP)
        row["accumulation"] = bool(d is not None and d >= DELTA_ACCUM_PP)
        _write(row)
        return row
    except Exception:
        return None
