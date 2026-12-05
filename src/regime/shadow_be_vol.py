# -*- coding: utf-8 -*-
"""SHADOW BE-VOL (K217, 01/12) — cross-check volume Birdeye vs bar engine.
LOG-ONLY, NOL GATE (pola shadow_vr_entry.py K137 & shadow_exit.py 13/10).

Latar:
  * Bar 4h engine berasal dari rantai gecko → gecko_ds → gmgn (K188b: Solana
    tak pakai onchain_candles). Gate vr (K84/K137) menghitung dari bar ini —
    kalau volume bar engine menyimpang dari realita pasar, vr salah.
  * Birdeye token_overview menyediakan volume-24h INDEPENDEN (key sudah ada
    di .env, jalur sudah terpakai K216 utk top10) → 1 call saat BUY saja
    (event langka), cooldown 30m saat gagal, dedupe per jam per token.
  * Hipotesis terbuka: rasio be_v24h / bars_vol24 ~1 = bar engine sehat;
    deviasi besar = vr engine distorsi sumber bar. Uji split-waktu OOS
    setelah n>=20 baris ber-rasio, BARU dipertimbangkan sebagai gate.

Kontrak keselamatan (sama dgn shadow_vr_entry.py):
  * TIDAK mengubah keputusan trading apa pun — hanya append baris JSON ke
    logs/regime_shadow_be_vol.jsonl. Tidak menyentuh state/jurnal/posisi.
  * Fail-open: semua error ditelan (return None) — loop trading tak terganggu.
  * Tanpa key → row tetap ditulis dgn reason=no_key (coverage jujur), tanpa
    cooldown spam. Fetch gagal/kuota → cooldown 30m, row dgn be_* = None.
  * Rollback: config.shadow_be_vol_enabled=False + restart (1 flag).

Baris yang ditulis (saat BUY, semua regime):
  ts, iso, event, token16, symbol, regime, vr (rumus sama dgn K137),
  bars_vol24 (Σ vol 6 bar terakhir = 24h dari bar engine, None bila <6 bar),
  be_v24h_usd (volume 24h Birdeye), be_holder, be_ratio
  (be_v24h / bars_vol24, None bila salah satu kosong), be_keys (12 key
  pertama respons — utk verifikasi nama field live sekali di awal).
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_be_vol.jsonl"
ENV_PATH = ROOT / ".env"

BE_COOLDOWN_S = 30 * 60.0   # sama dgn K216: jangan spam Birdeye saat kuota habis

_STATE = {"be_fail_ts": 0.0}

# dedupe: 1 baris per (token16, jam) — BUY bisa muncul ulang di cycle berikut
SEEN: set = set()
SEEN_MAX = 4096


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def _env_line(prefix: str) -> str | None:
    """Baca satu variabel dari ROOT/.env (pola whale_top10.py K216)."""
    try:
        for line in open(ENV_PATH, encoding="utf-8", errors="ignore"):
            if line.startswith(prefix):
                v = line.split("=", 1)[1].strip()
                return v or None
    except Exception:
        pass
    return None


def _be_fetch(token_full: str) -> dict | None:
    """Birdeye token_overview → dict `data`, atau None (fail-open + cooldown).

    Dipisah dari observe_buy supaya tes bisa monkeypatch tanpa jaringan.
    """
    now = time.time()
    if now - _STATE["be_fail_ts"] < BE_COOLDOWN_S:
        return None
    key = _env_line("BIRDEYE_API_KEY=")
    if not key:
        return None
    try:
        url = ("https://public-api.birdeye.so/defi/token_overview?"
               f"address={urllib.parse.quote(str(token_full))}")
        req = urllib.request.Request(url, headers={
            "X-API-KEY": key, "x-chain": "solana", "accept": "application/json"})
        d = json.loads(urllib.request.urlopen(req, timeout=15).read())
        if d.get("success") is False:
            _STATE["be_fail_ts"] = now   # kuota habis / error API → cooldown
            return None
        data = d.get("data")
        return data if isinstance(data, dict) else None
    except Exception:
        _STATE["be_fail_ts"] = now
        return None


def _bars_vol24(st) -> float | None:
    """Σ vol 6 bar terakhir (4h × 6 = 24h) dari bar engine. None bila <6 bar."""
    bars = getattr(st, "bars_4h", None) or []
    if len(bars) < 6:
        return None
    vols = [_f(b[5]) for b in bars[-6:]]
    if any(v is None for v in vols):
        return None
    return round(sum(vols), 2)


def _vr_from_bars(st) -> float | None:
    """vr = (rata vol 3 bar terakhir) / (rata vol 6 bar sebelumnya) — rumus
    identik dgn shadow_vr_entry.py supaya dua dataset bisa di-join."""
    bars = getattr(st, "bars_4h", None) or []
    if len(bars) < 9:
        return None
    rec = [_f(b[5]) for b in bars[-3:]]
    pri = [_f(b[5]) for b in bars[-9:-3]]
    if all(rec) and any(pri) and sum(pri):
        return round(sum(rec) / len(rec) / (sum(pri) / len(pri)), 2)
    return None


def _write(row: dict) -> None:
    try:
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, separators=(",", ":")) + "\n")
    except Exception:
        pass


def observe_buy(cfg, st, token16: str, symbol: str, token_full: str,
                regime: str, ev_price=None, ts: float | None = None) -> dict | None:
    """Catat snapshot volume engine vs Birdeye saat BUY. Aman: tak pernah raise."""
    try:
        if not getattr(cfg, "shadow_be_vol_enabled", False):
            return None
        now = float(ts if ts is not None else time.time())
        k = (str(token16), round(now // 3600, 0))  # dedupe per jam per token
        if k in SEEN:
            return None
        SEEN.add(k)
        if len(SEEN) > SEEN_MAX:
            SEEN.clear()

        bars_vol24 = _bars_vol24(st)
        vr = _vr_from_bars(st)
        reason = None
        if not token_full:
            reason, data = "no_addr", None
        else:
            data = _be_fetch(str(token_full))
            if data is None:
                reason = "cooldown_or_fail" if (
                    time.time() - _STATE["be_fail_ts"] < BE_COOLDOWN_S
                ) else "no_key"
        be_v24h = None
        be_holder = None
        be_keys = None
        if isinstance(data, dict):
            be_v24h = _f(data.get("v24hUSD"))
            if be_v24h is None:
                be_v24h = _f(data.get("v24USD"))       # varian nama field
            if be_v24h is None:
                be_v24h = _f(data.get("volume24hUSD"))  # varian lain
            be_holder = _f(data.get("holder"))
            try:
                be_keys = sorted(str(x) for x in data.keys())[:12]
            except Exception:
                be_keys = None
            if be_v24h is None:
                reason = "no_field"  # data ada tapi field volume tak dikenali
        be_ratio = None
        if be_v24h is not None and bars_vol24 not in (None, 0):
            be_ratio = round(be_v24h / bars_vol24, 2)

        row = {
            "ts": round(now, 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "event": "be_vol",
            "token16": str(token16),
            "symbol": str(symbol or ""),
            "regime": str(regime or ""),
            "vr": vr,
            "bars_vol24": bars_vol24,
            "be_v24h_usd": be_v24h,
            "be_holder": be_holder,
            "be_ratio": be_ratio,
            "reason": reason,
            "be_keys": be_keys,
            "n_bars": len(getattr(st, "bars_4h", None) or []),
            "mcap_usd": _f(getattr(st, "mcap_usd", None)),
            "entry_px": _f(ev_price),
        }
        _write(row)
        return row
    except Exception:
        return None
