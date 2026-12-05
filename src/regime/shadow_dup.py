# -*- coding: utf-8 -*-
"""SHADOW-DUP (K158c, 10/11) — bayangan kandidat BUY yang kontraknya klon/
kembar symbol dari token lain yang sudah dikenal engine (state hidup + created
lebih awal / likuiditas lebih besar).

Latar (sesi 10/11, census klon):
  * 16% state (181/1128) punya symbol duplikat antar-kontrak (72 grup).
  * Kasus pemicu: ANTHROPIG asli 0x351ab2 (liq $484k, mati 05/10) vs klon
    0x04d6aa (liq $571, mcap $1M) — klon pump +81%/+506% di pool zombie dan
    membuat vonis shadow-blocked "GATE SALAH" palsu (K158b).
  * 35% baris blok BVR berasal dari grup duplikat → jendela scan/gate terbuang.
  * 0 kasus dobel-entry nyata → belum ada bukti kerugian langsung, jadi ini
    SHADOW (log-only) untuk mengukur outcome klon sebelum dipromosikan gate.

Definisi kandidat (pure, tanpa network):
  dipanggil saat BUY READY (sebelum quality gate). Kandidat = klon bila ADA
  state lain (token beda) dengan symbol sama (case-insensitive) yang:
    - state-nya hidup (bar terakhir <= DUP_ALIVE_MAX_S), DAN
    - dibuat lebih awal (pool_created_ts lebih kecil), ATAU likuiditas >= 5x.
  Heuristik symbol saja BOCOR ke ticker generik (MEME/AI/GME) → karena ini
  log-only, bocornya hanya "kerusakan data", bukan kerugian P&L. Kriteria
  promosi ke gate: n>=30, outcome T+24 klon konsisten negatif TRAIN & OOS,
  dan tidak menimpa token asli.

Kontrak keselamatan (sama dgn shadow_floor_alt.py K147 / shadow_bcflip K157):
  * LOG-ONLY, NOL GATE — TIDAK mengubah keputusan trading; hanya append JSONL
    ke logs/regime_shadow_dup.jsonl. Tidak menyentuh state/jurnal/posisi.
  * Fail-open: semua error ditelan (return None) — loop trading tak terganggu.
  * Dedup per token (satu kandidat dicatat sekali per jendela DUP_RELOG_S).
  * Rollback: cfg.shadow_dup_enabled=False + restart (1 flag).

Baris JSONL:
  event=DUP: ts, iso, token16, symbol, regime, twin16 (lawannya), twin_alive,
    twin_older, twin_liq_ratio, reason, mcap_usd, liquidity_usd, vr, entry_px,
    n_bars.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_dup.jsonl"

DUP_ALIVE_MAX_S = 3 * 24 * 3600   # state lawan dianggap hidup: bar terakhir <= 3 hari
DUP_LIQ_RATIO = 5.0               # lawan likuid >= 5x kandidat → dominan (klon tipis)
DUP_RELOG_S = 6 * 3600            # re-log kandidat yang sama paling cepat 6 jam sekali
STATE_DIR = ROOT / "logs" / "regime_state"

# cache nama file state (alamat penuh) — diperbarui tiap scan bila kosong
_ADDR_CACHE: list | None = None
_LAST_SEEN: dict = {}   # token16 kandidat -> ts log terakhir


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def _append(row: dict) -> None:
    with PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _addr_list() -> list:
    """Daftar alamat state (42-char) — scan dir sekali, refresh saat kosong."""
    global _ADDR_CACHE
    try:
        if _ADDR_CACHE is None:
            _ADDR_CACHE = [p.stem.lower() for p in STATE_DIR.glob("*.json")]
    except Exception:
        _ADDR_CACHE = []
    return _ADDR_CACHE or []


def reset_cache() -> None:
    """Lupakan cache alamat (dipakai test)."""
    global _ADDR_CACHE, _LAST_SEEN
    _ADDR_CACHE = None
    _LAST_SEEN = {}


def find_twin(symbol: str, self_token: str, self_created, self_liq,
              states_dir=None, ts: float | None = None) -> dict | None:
    """Cari kembar symbol paling dominan BUKAN self.

    Pure & fail-open: baca file state JSON langsung (tanpa TokenState import —
    menghindari dependensi berat). `ts` = acuan waktu "sekarang" (default
    time.time()) — diisi caller agar deterministik (test) & konsisten dgn ts
    event. Return dict twin {token, alive, older, liq_ratio, created, liq,
    symbol} atau None.
    """
    try:
        sym = str(symbol or "").strip().upper()
        if not sym or len(sym) < 2:
            return None
        self_token = str(self_token or "").lower()
        self_created = _f(self_created) or 0.0
        self_liq = _f(self_liq) or 0.0
        best = None
        now = _f(ts) or time.time()
        for addr in _addr_list():
            if addr == self_token:
                continue
            if states_dir is not None:
                p = states_dir / f"{addr}.json"
            else:
                p = STATE_DIR / f"{addr}.json"
            try:
                s = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if str(s.get("symbol") or "").strip().upper() != sym:
                continue
            bars = s.get("bars_4h") or []
            alive = bool(bars) and now - float(bars[-1][0]) <= DUP_ALIVE_MAX_S
            created = _f(s.get("pool_created_ts")) or 0.0
            liq = _f(s.get("liquidity_usd")) or 0.0
            older = bool(created) and (not self_created or created < self_created)
            liq_ratio = (liq / self_liq) if self_liq > 0 else None
            dominant = older or (liq_ratio is not None and liq_ratio >= DUP_LIQ_RATIO)
            if not (alive and dominant):
                continue
            score = (1 if older else 0) + (1 if liq_ratio and liq_ratio >= DUP_LIQ_RATIO else 0)
            cand = {"token": addr, "symbol": s.get("symbol"), "alive": alive,
                    "older": older, "liq_ratio": liq_ratio, "created": created,
                    "liq": liq, "score": score}
            if best is None or cand["score"] > best["score"]:
                best = cand
        return best
    except Exception:
        return None


def observe_buy(cfg, st, token16: str, symbol: str, regime: str,
                vr=None, ev_price=None, ts: float | None = None) -> dict | None:
    """Catat kandidat BUY yang punya kembar symbol dominan. LOG-ONLY.

    Dipanggil di loop utama untuk tiap event BUY (semua regime) SEBELUM
    quality/liq gate — kandidat belum tentu lolos gate, itu justru data:
    kita ukur outcome klon apa pun yang muncul di pintu entry.
    Aman: tak pernah raise. Return row bila tercatat (utk test), None selainnya.
    """
    try:
        if not getattr(cfg, "shadow_dup_enabled", False):
            return None
        now = float(ts if ts is not None else time.time())
        sym = str(symbol or "").strip()
        if not sym:
            return None
        token16 = str(token16 or "")
        # dedup re-log
        if now - _LAST_SEEN.get(token16, 0.0) < DUP_RELOG_S:
            return None

        twin = find_twin(sym, getattr(st, "token", "") or token16,
                         getattr(st, "pool_created_ts", None),
                         getattr(st, "liquidity_usd", None), ts=now)
        if twin is None:
            return None
        px = _f(ev_price) or 0.0
        row = {
            "event": "DUP", "ts": round(now, 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "token16": token16, "symbol": sym,
            "regime": str(regime or ""),
            "twin16": twin["token"][:16], "twin_symbol": twin.get("symbol"),
            "twin_alive": twin["alive"], "twin_older": twin["older"],
            "twin_liq_ratio": (round(twin["liq_ratio"], 2)
                               if twin.get("liq_ratio") is not None else None),
            "twin_liq_usd": twin["liq"],
            "reason": ("older" if twin["older"] else "") +
                      ("+liq5x" if twin.get("liq_ratio") is not None
                       and twin["liq_ratio"] >= DUP_LIQ_RATIO else ""),
            "mcap_usd": _f(getattr(st, "mcap_usd", None)),
            "liquidity_usd": _f(getattr(st, "liquidity_usd", None)),
            "vr": _f(vr), "entry_px": px,
            "n_bars": len(getattr(st, "bars_4h", None) or []),
        }
        _append(row)
        _LAST_SEEN[token16] = now
        if len(_LAST_SEEN) > 512:
            _LAST_SEEN.clear()
        return row
    except Exception:
        return None
