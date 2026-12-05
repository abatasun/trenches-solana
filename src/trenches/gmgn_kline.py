"""GMGN kline fallback — OHLCV via gmgn-cli saat GeckoTerminal rate-limited.

Data-source isolation: hanya modul ini yang boleh panggil gmgn-cli utk kline.
Format output disamakan dgn GeckoTerminal OHLCV (list [ts, o, h, l, c, vol])
supaya candlefeed/collect bisa pakai tanpa tahu sumbernya.

Batasan CLI: maks ~100 candle per call → fetch bertahap per window 100 bar.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

_CMD_CANDIDATES = [
    str(Path(os.environ.get("APPDATA", "")) / "npm" / "gmgn-cli.cmd")
    if os.environ.get("APPDATA") else "",
    "gmgn-cli",
]

_last_call_ts = 0.0


def _cmd() -> list[str]:
    for c in _CMD_CANDIDATES:
        if c and Path(c).exists():
            return [c]
    return ["gmgn-cli"]


def _throttle(min_gap_s: float = 1.0) -> None:
    global _last_call_ts
    now = time.time()
    wait = _last_call_ts + min_gap_s - now
    if wait > 0:
        time.sleep(wait)
    _last_call_ts = time.time()



# ---------- TTL disk-cache (hemat kuota IP: GMGN limit per-IP) ----------
# Token info dipanggil ULANG tiap cycle untuk token yang sama. Bukti log shim
# 04/10 (9,1 jam): 952 call token info / 426 alamat unik → cache 6 jam potong 55%.
# Override: GMGN_CACHE_OFF=1 | GMGN_INFO_TTL_S=<detik> | GMGN_CACHE_FILE=<path>
_CACHE_OFF = str(os.environ.get("GMGN_CACHE_OFF", "")).lower() in ("1", "true", "yes")
_KLINE_TTL_S = float(os.environ.get("GMGN_KLINE_TTL_S", "1800"))   # 30 menit
_CACHE_MAX = 400
_CACHE_PATH = Path(os.environ.get("GMGN_CACHE_FILE") or
                   (Path(__file__).resolve().parents[2] / "data" / "gmgn_cache_kline.json"))


def _cache_all() -> dict:
    try:
        d = json.loads(_CACHE_PATH.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _cache_get(cat: str, key: str, ttl_s: float):
    if _CACHE_OFF:
        return None
    ent = _cache_all().get(f"{cat}|{key}")
    if not isinstance(ent, dict):
        return None
    if (time.time() - float(ent.get("ts") or 0)) > ttl_s:
        return None
    return ent.get("data")


def _cache_put(cat: str, key: str, data) -> None:
    if _CACHE_OFF or data is None:
        return
    c = _cache_all()                      # baca-segar → aman antar-proses
    c[f"{cat}|{key}"] = {"ts": time.time(), "data": data}
    if len(c) > _CACHE_MAX:
        for k in sorted(c, key=lambda k: (c[k] or {}).get("ts") or 0)[:len(c) - _CACHE_MAX]:
            c.pop(k, None)
    try:
        _CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _CACHE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(c, separators=(",", ":")), encoding="utf-8")
        tmp.replace(_CACHE_PATH)
    except Exception:
        pass


def _log_hit(cat: str, key: str) -> None:
    print(f"[gmgn-cache] HIT {cat} {key} — 0 call ke GMGN")

def _fetch_kline_raw(token_address: str, chain: str, resolution: str = "1h",
               time_from: int | None = None, time_to: int | None = None,
               max_candles: int = 1000) -> list[list] | None:
    """OHLCV via gmgn-cli. Returns [[ts, o, h, l, c, vol], ...] ascending,
    atau None kalau CLI gagal/tidak tersedia.

    Memanggil berulang (window ~100 bar) sampai max_candles tercapai.
    """
    if time_to is None:
        time_to = int(time.time())
    if time_from is None:
        # resolve detik per bar
        mult = {"30s": 30, "1m": 60, "5m": 300, "15m": 900,
                "1h": 3600, "4h": 14400, "1d": 86400}
        step = mult.get(resolution, 3600)
        time_from = time_to - max_candles * step

    all_rows: list[list] = []
    cursor_to = time_to
    seen_ts: set[int] = set()

    for _ in range(12):  # hard cap 12 window (~1200 bar)
        _throttle()
        try:
            r = subprocess.run(
                [*_cmd(), "market", "kline", "--chain", chain,
                 "--address", token_address, "--resolution", resolution,
                 "--from", str(max(0, cursor_to - 100 * _step_seconds(resolution))),
                 "--to", str(cursor_to), "--raw"],
                capture_output=True, text=True, timeout=60)
        except Exception:
            return None
        if r.returncode != 0:
            break
        try:
            j = json.loads(r.stdout)
        except Exception:
            break
        lst = j.get("list") or []
        if not lst:
            break
        new = 0
        for c in lst:
            ts = int(c["time"] / 1000)
            if ts in seen_ts:
                continue
            seen_ts.add(ts)
            all_rows.append([ts, float(c["open"]), float(c["high"]),
                             float(c["low"]), float(c["close"]),
                             float(c.get("volume") or 0)])
            new += 1
        if not new or len(all_rows) >= max_candles:
            break
        oldest = min(r[0] for r in all_rows)
        if oldest <= time_from:
            break
        cursor_to = oldest - 1

    all_rows.sort(key=lambda r: r[0])
    return all_rows[:max_candles] if all_rows else None


def _step_seconds(resolution: str) -> int:
    mult = {"30s": 30, "1m": 60, "5m": 300, "15m": 900,
            "1h": 3600, "4h": 14400, "1d": 86400}
    return mult.get(resolution, 3600)


def gmgn_kline(token_address: str, chain: str, resolution: str = "1h",
               time_from: int | None = None, time_to: int | None = None,
               max_candles: int = 1000) -> list[list] | None:
    """Wrapper ber-cache di atas _fetch_kline_raw (kuota IP).

    Cache per (chain, address, resolution, max_candles) TTL GMGN_KLINE_TTL_S
    (default 1800s). 4h candle tidak berubah cepat → 30 menit aman + dedupe
    call dalam satu cycle (bukti log: potong 41%).
    """
    key = f"{chain}:{token_address.lower()}:{resolution}:{max_candles}"
    hit = _cache_get("kline", key, _KLINE_TTL_S)
    if hit is not None:
        _log_hit("market kline", key)
        return hit
    rows = _fetch_kline_raw(token_address, chain, resolution, time_from, time_to, max_candles)
    if rows:
        _cache_put("kline", key, rows)
    return rows

