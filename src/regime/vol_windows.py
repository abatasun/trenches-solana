# -*- coding: utf-8 -*-
"""vol_windows.py — K215 (30/11): window volume mikro 1m/20m + top10-holder
tracking utk indikator share ChatGPT (share 6b0c7977) yang belum tersedia.

KESENJANGAN YANG DITUTUP (audit 30/11):
  * VR 1m/20m share butuh volume mikro. Yang sudah ada:
      - vol_ratio engine (bar 4h, 3-bar vs 6-bar) — terlalu kasar utk VR mikro
      - K140/K153/K155 shadow_bs_fetch (m5/m15/h1) — SEKALI per entry, bukan
        kontinu per posisi
    Modul ini mengukur VR = vol_1m / (vol_20m / 20) KONTINU per posisi open,
    tiap tick K85 (90s), via GeckoTerminal /trades (reuse K155 — pacing &
    rate-limit sudah terbukti live 07/11).
  * Whale/top-holder: SUDAH ada (K212 whale_top10.py, TTL 6j) — modul ini
    TIDAK duplikasi; ia hanya membaca _CACHE whale_top10 utk kolom audit
    whale_cov/whale_exit/whale_delta di baris VR (satu baris = gambaran utuh).

DESAIN 2-TICK NON-BLOCKING (lesson live 23:2x — v1 selalu bolong):
  Tick-1: resolve pool (GT /pools) → cache addr. TANPA sleep.
  Tick-2 (+90s): fetch /trades dgn pool cache → baris VR.
  Dua call GT dalam 10s = pacing ("pacing") → v1 menyusun keduanya dalam 1
  call → call kedua SELALU pacing → None selamanya. Kini antar-call dipisah
  tick (90s >> pacing 10s) dan thread K85 TIDAK PERNAH di-sleep (latensi SL
  real-time terjaga; call API tunggal timeout 8s = worst case).

KONTRAK jsonl (logs/regime_vol_windows.jsonl), event "vr":
  ts, iso, token16, symbol, regime,
  vol_1m, vol_20m, vr_1m_20m,            # USD-weighted, share-style
  vbuy_1m, vsell_1m, bs_1m,              # bonus: buy/sell USD 1m
  trades_n, src ("gt"), whale_cov, whale_exit, whale_delta (baca K212)

Keselamatan (pola K155/K212):
  * LOG-ONLY, nol efek keputusan. Fail-open: tak pernah raise.
  * 1 posisi per tick (round-robin engine) + pacing bersama K155 → 1-2 call
    GT/90s, jauh di bawah budget.
  * Cache TTL 70s/token: sukses & hard-fail di-cache (anti hammer); "pacing"
    & "deferred" TIDAK di-cache (retry tick berikutnya).
  * Rollback: vol_windows_enabled=False + restart (1 flag).

CATATAN JUJUR: GT /trades limit 1000 ≈ jangkauan 1-3j pool aktif — window
20m selalu tercakup utk pool likuid. window_partial=True = daftar terpotong
limit (20m bisa tak tercakup penuh); pool sepi tanpa trade = volume nol ASLI
(AMM), bukan partial.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_vol_windows.jsonl"

WIN_SHORT_S = 60.0        # 1 menit
WIN_LONG_S = 1200.0       # 20 menit
CACHE_TTL_S = 70.0        # >= interval tick K85 (90s → 1 fetch/tick)
GT_MIN_INTERVAL_S = 10.0  # pacing GT bersama (sama dgn shadow_bs_fetch K155)
GT_TIMEOUT_S = 8
GT_TRADES_LIMIT = 1000
POOL_TTL_S = 6 * 3600.0   # umur cache addr pool

# Reuse fetch GT di shadow_bs_fetch (SATU sumber pacing per proses — dua
# pacing independen akan menabrak rate-limit yang sama).
try:
    from .shadow_bs_fetch import _gt_get_json, _gt_parse_ts  # type: ignore
except Exception:  # sandbox/test tanpa paket lengkap — fallback minimal
    _gt_get_json = None
    _gt_parse_ts = None

_GT_LAST = {"ts": 0.0}    # mirror lokal (modul ini sendiri, tanpa efek ke K155)
_POOL: dict = {}          # token16 -> {"addr", "ts", "network"}
_CACHE: dict = {}         # token16 -> {"ts", "data"| None}  (sukses/hard-fail)
_CACHE_MAX = 512
_RR = {"i": 0}
# [K225 01/12] pool kandidat scan (FIFO cap): token lolos pre-filter K218
# diregistrasi di sini supaya VR mikro terukur utk token NON-posisi.
_CAND_POOL: list = []     # FIFO, cap di-set via register_candidate(cap)
_CAND_CAP = 6
_CAND_META: dict = {}     # token16 -> {"token_full","symbol","regime","ts"}


def register_candidate(token16: str, token_full: str = "", symbol: str = "",
                       regime: str = "", cap: int = 6) -> int:
    """[K225] Registrasi 1 kandidat scan ke pool VR round-robin (dipanggil
    engine tiap token lolos pre-filter). FIFO: kandidat baru menggeser yang
    terlama; meta disimpan utk fetch VR oleh thread K85. Fail-open."""
    global _CAND_CAP
    try:
        _CAND_CAP = max(1, int(cap))
        t16 = str(token16)[:16]
        if not t16:
            return len(_CAND_POOL)
        _CAND_META[t16] = {"token_full": str(token_full or ""),
                           "symbol": str(symbol or t16[:8]),
                           "regime": str(regime or ""), "ts": time.time()}
        if t16 not in _CAND_POOL:
            _CAND_POOL.append(t16)
        while len(_CAND_POOL) > _CAND_CAP:
            _out = _CAND_POOL.pop(0)
            _CAND_META.pop(_out, None)
            print(f"[K225] kandidat VR keluar pool (FIFO cap {_CAND_CAP}): {_out}")
        return len(_CAND_POOL)
    except Exception:
        return len(_CAND_POOL)


def observe_candidate_tick(cfg, token16) -> None:
    """[K225] Fetch VR utk 1 kandidat scan (dipanggil thread K85 saat RR
    memilih token yang BUKAN posisi open). Fail-open."""
    try:
        t16 = str(token16)[:16]
        m = _CAND_META.get(t16)
        if not m:
            return
        observe_tick(cfg, t16, m["token_full"], m["symbol"], m["regime"],
                     chain=getattr(cfg, "network", None))
    except Exception:
        pass


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def reset() -> None:
    """Reset state (dipakai test)."""
    _CACHE.clear()
    _POOL.clear()
    _GT_LAST["ts"] = 0.0
    _RR["i"] = 0


def pick_round_robin(items: list) -> object | None:
    """Pilih 1 kandidat bergiliran (dipanggil engine tiap tick K85).

    Tick 90s + pacing GT 10s → MAKSIMAL 1-2 fetch GT per tick aman. Round-
    robin menjamin semua posisi open terukur merata (n posisi × 90s/putaran).
    [K225] items = posisi open + pool kandidat scan (merged FIFO, cap total
    tetap — posisi open TETAP diukur, kandidat mengisi sisa slot).
    """
    try:
        live = [x for x in (items or []) if x]
        # [K225] budget dinamis: total target rotasi ≈ _CAND_CAP → 1 fetch/tick
        # × 90s × ~6 target ≈ 9 menit ≤ TTL VR 10 menit. Kandidat lebih dari
        # sisa slot tetap antre di pool (FIFO) tanpa memperlambat rotasi.
        cand = [c for c in _CAND_POOL if c not in live][:max(0, _CAND_CAP - len(live))]
        merged = live + cand
        if not merged:
            return None
        pick = merged[_RR["i"] % len(merged)]
        _RR["i"] = (_RR["i"] + 1) % max(len(merged), 1)
        return pick
    except Exception:
        return None


def _write(row: dict) -> None:
    try:
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, separators=(",", ":")) + "\n")
    except Exception:
        pass


def _network_for(chain: str | None) -> str:
    """Id jaringan GT: 4663/robinhood → 'robinhood'; solana → 'solana'."""
    c = str(chain or "").lower()
    if "sol" in c:
        return "solana"
    return "robinhood"


def fetch_vr(full_addr: str, network: str = "robinhood",
             tok16: str = "", now: float | None = None) -> dict | None:
    """VR mikro 2-tick (v2): tick genap resolve pool, tick ganjil fetch trades.

    Return:
      {"src": "deferred"}              — pool baru di-cache; trades tick depan
      {"src": "pacing"}                — GT sedang pacing; retry tick depan
      {"src": "gt", vol_1m, ...}       — sukses (row layak tulis)
      None                             — hard fail (pool kosong / bolong)
    """
    try:
        if _gt_get_json is None or _gt_parse_ts is None:
            return None
        now = float(now if now is not None else time.time())
        # [K215b] Solana mint = base58 CASE-SENSITIVE — jangan lowercase.
        # EVM: lowercase biar aman checksum/case pemanggil.
        addr_q = (str(full_addr) if network == "solana"
                  else str(full_addr).lower())
        key = str(tok16 or full_addr)
        rec = _POOL.get(key)
        pool = (rec.get("addr") if rec
                and rec.get("network") == network
                and now - float(rec.get("ts") or 0) < POOL_TTL_S else None)
        if not pool:
            st, d = _gt_get_json(
                f"/networks/{network}/tokens/{addr_q}/pools?page=1")
            if st == "pacing":
                return {"src": "pacing"}
            items = (d or {}).get("data") or []
            if not items:
                return None

            def _liq(p):
                try:
                    return float((p.get("attributes") or {})
                                 .get("reserve_in_usd") or 0)
                except Exception:
                    return 0.0

            pa = ((max(items, key=_liq)).get("attributes") or {}).get("address")
            if not pa:
                return None
            if len(_POOL) >= _CACHE_MAX:
                _POOL.clear()
            _POOL[key] = {"addr": pa, "ts": now, "network": network}
            return {"src": "deferred"}  # trades di tick berikutnya (tanpa sleep)
        st2, d2 = _gt_get_json(
            f"/networks/{network}/pools/{pool}/trades?limit={GT_TRADES_LIMIT}")
        if st2 == "pacing":
            return {"src": "pacing"}
        trades = (d2 or {}).get("data") or []
        if not trades:
            return None
        b1 = s1 = b20 = s20 = 0.0
        n1 = n20 = 0
        for t in trades:
            a = t.get("attributes") or {}
            ts = _gt_parse_ts(a.get("block_timestamp") or "")
            if ts is None:
                continue
            age = now - ts
            if age > WIN_LONG_S:
                continue
            v = _f(a.get("volume_in_usd")) or 0.0
            buy = 1 if (a.get("kind") == "buy") else 0
            if age <= WIN_SHORT_S:
                b1 += v if buy else 0.0
                s1 += 0.0 if buy else v
                n1 += 1
            b20 += v if buy else 0.0
            s20 += 0.0 if buy else v
            n20 += 1
        partial = bool(len(trades) >= GT_TRADES_LIMIT)
        out = {
            "vol_1m": round(b1 + s1, 2),
            "vol_20m": round(b20 + s20, 2),
            "vbuy_1m": round(b1, 2),
            "vsell_1m": round(s1, 2),
            "bs_1m": (round(b1 / s1, 3) if s1 > 0 else None),
            "trades_n": n20,
            "window_partial": partial,
            "src": "gt",
        }
        # VR share-style: vol 1m vs rata-rata vol/menit window 20m.
        # Window sepi (n20==0) → None (tak terdefinisi), jangan 0/div0.
        out["vr_1m_20m"] = (round((b1 + s1) / ((b20 + s20) / 20.0), 3)
                            if (b20 + s20) > 0 else None)
        return out
    except Exception:
        return None


def observe_tick(cfg, token16: str, token_full: str | None,
                 symbol: str = "", regime: str = "", chain: str | None = None,
                 ts: float | None = None) -> dict | None:
    """Snapshot VR mikro 1 posisi per panggilan (dipanggil tick K85).

    Round-robin DI PEMANGGIL (satu posisi/tick). Cache TTL 70s utk sukses &
    hard-fail; pacing/deferred tak di-cache (retry tick depan). Log-only,
    fail-open. Return row yang ditulis (utk test) atau None.
    """
    try:
        if not getattr(cfg, "vol_windows_enabled", False):
            return None
        if not token_full:
            return None
        tok = str(token16)
        now = float(ts if ts is not None else time.time())
        rec = _CACHE.get(tok)
        if rec and (now - float(rec.get("ts") or 0)) < CACHE_TTL_S:
            return None  # barusan diukur — anti spam antar tick cepat
        net = _network_for(chain)
        data = fetch_vr(token_full, network=net, tok16=tok, now=now)
        src = (data or {}).get("src")
        if src in ("pacing", "deferred"):
            return None  # TIDAK di-cache — tick berikutnya lanjut
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.clear()
        _CACHE[tok] = {"ts": now, "data": data}  # sukses & hard-fail
        if data is None:
            return None
        # baca sinyal whale dari K212 (tanpa duplikasi state)
        whale_cov = whale_exit = None
        whale_delta = None
        try:
            from .whale_top10 import _CACHE as _W
            w = _W.get(tok) or {}
            if w.get("top10") is not None:
                whale_cov = True
            whale_delta = _f(w.get("delta"))
            whale_exit = bool(w.get("whale_exit"))
        except Exception:
            pass
        row = {
            "ts": round(now, 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "event": "vr",
            "token16": tok,
            "symbol": str(symbol or ""),
            "regime": str(regime or ""),
            **data,
            "whale_cov": whale_cov,
            "whale_exit": whale_exit,
            "whale_delta": whale_delta,
        }
        _write(row)
        return row
    except Exception:
        return None
