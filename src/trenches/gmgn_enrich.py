"""GMGN enrichment — token info/pool/holders untuk KARNE fields baru.

Data-source isolation: hanya modul ini yang memanggil gmgn-cli utk enrichment.
Semua fungsi pure-parse; caller (karne/live_paper) yang memutuskan.

Output disimpan sebagai dict polos supaya bisa di-JSON-kan ke state file.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

_CMD = [
    str(Path(os.environ.get("APPDATA", "")) / "npm" / "gmgn-cli.cmd")
    if os.environ.get("APPDATA") else "gmgn-cli",
    "gmgn-cli",
]


def _cmd() -> list[str]:
    for c in _CMD:
        if Path(c).exists():
            return [c]
    return ["gmgn-cli"]


def _run(args: list[str], timeout: int = 45) -> dict | None:
    try:
        r = subprocess.run([*_cmd()] + args, capture_output=True,
                           text=True, timeout=timeout)
        if r.returncode != 0:
            return None
        return json.loads(r.stdout)
    except Exception:
        return None



# ---------- TTL disk-cache (hemat kuota IP: GMGN limit per-IP) ----------
# Token info dipanggil ULANG tiap cycle untuk token yang sama. Bukti log shim
# 04/10 (9,1 jam): 952 call token info / 426 alamat unik → cache 6 jam potong 55%.
# Override: GMGN_CACHE_OFF=1 | GMGN_INFO_TTL_S=<detik> | GMGN_CACHE_FILE=<path>
_CACHE_OFF = str(os.environ.get("GMGN_CACHE_OFF", "")).lower() in ("1", "true", "yes")
_INFO_TTL_S = float(os.environ.get("GMGN_INFO_TTL_S", "21600"))     # 6 jam
_CACHE_MAX = 1500
_CACHE_PATH = Path(os.environ.get("GMGN_CACHE_FILE") or
                   (Path(__file__).resolve().parents[2] / "data" / "gmgn_cache_info.json"))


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

def enrich_token(token_address: str, chain: str = "robinhood",
                 with_holders: bool = False) -> dict | None:
    """Kumpulkan data enrichment GMGN untuk 1 token (info + pool [+ holders]).

    Return dict berisi field KARNE-ready, atau None kalau gagal.
    Field KARNE yang terisi:
      - lp_locked_ratio     (dari token info locked_ratio)
      - dev_creator_status  (creator_close / holding)
      - dev_launch_count    (creator_open_count)
      - dev_best_ath_mc     (ath_token_info.ath_mc)
      - dev_twitter_renames (twitter_name_change_history count)
      - dev_dexscreener_ad  (dexscr_ad / boost)
      - cto_flag            (community takeover)
      - holder_count, total_top10_rate
      - distribusi: holder tags (bundle/rat/sniper/fresh/fomo counts) + suspicious
    """
    _ck = f"{chain}:{token_address.lower()}"
    info = _cache_get("info", _ck, _INFO_TTL_S)
    if info is not None:
        _log_hit("token info", _ck)
    else:
        info = _run(["token", "info", "--chain", chain, "--address", token_address, "--raw"])
        if info:
            _cache_put("info", _ck, info)
    if not info:
        return None

    out: dict = {"token": token_address, "chain": chain, "ts": time.time()}
    dev = info.get("dev") or {}
    out["lp_locked_ratio"] = _f(info.get("locked_ratio"))
    out["holder_count"] = _i(info.get("holder_count"))
    out["liquidity_usd"] = _f(info.get("liquidity"))
    out["dev_creator_status"] = dev.get("creator_token_status")
    out["dev_creator_balance"] = _f(dev.get("creator_token_balance"))
    out["dev_launch_count"] = _i(dev.get("creator_open_count"))
    ath = dev.get("ath_token_info") or {}
    out["dev_best_ath_mc"] = _f(ath.get("ath_mc"))
    out["dev_twitter_renames"] = len(dev.get("twitter_name_change_history") or [])
    out["dev_twitter_tokens"] = _i(dev.get("twitter_create_token_count"))
    out["dev_dexscreener_ad"] = _i(dev.get("dexscr_ad"))
    out["dev_dexscreener_boost"] = _i(dev.get("dexscr_boost_fee"))
    out["cto_flag"] = _i(dev.get("cto_flag"))
    out["top10_rate"] = _f(dev.get("top_10_holder_rate"))
    out["launchpad"] = info.get("launchpad_platform")
    out["fund_from"] = dev.get("fund_from") or ""
    # K96 (06/10): harga token dari payload GMGN — sumber INDEPENDEN dari feed
    # pool (DexScreener/Gecko). Dipakai gate engine utk deteksi feed yg
    # sebenarnya berisi harga QUOTE token (kasus 0x385f4f: bar $2.78 = harga AMC,
    # token sebenarnya $0.0175 → SL live palsu -99.4%).
    out["price"] = _gmgn_px(info.get("price"))

    if with_holders:
        h = _run(["token", "holders", "--chain", chain, "--address", token_address,
                  "--order-by", "amount_percentage", "--direction", "desc", "--raw"])
        lst = (h or {}).get("list") or []
        from collections import Counter
        tags: Counter = Counter()
        suspicious = 0
        bundle_like = 0
        for holder in lst:
            for t in (holder.get("tags") or []):
                tags[str(t)] += 1
            for t in (holder.get("maker_token_tags") or []):
                tags[str(t)] += 1
            if holder.get("is_suspicious"):
                suspicious += 1
            wt = str(holder.get("wallet_tag_v2") or "")
            if "BUNDLE" in wt.upper() or "RAT" in wt.upper():
                bundle_like += 1
        out["holder_tags"] = dict(tags)
        out["holder_suspicious"] = suspicious
        out["holder_bundle_like"] = bundle_like
        out["holder_sampled"] = len(lst)

    return out


def is_pre_migration(token_address: str, chain: str = "robinhood") -> bool | None:
    """K174 (14/11): True = token launchpad MASIH bonding curve (belum migrasi
    ke pool DEX). Token kelas ini tak punya pool DEX → semua jalur bar (gecko/
    gmgn/on-chain K173) memang tak tersedia → prune K46c-nya SAH, bukan kelas
    false-prune yang K173 selamatkan (kasus akar 0x04fabf OSSYRA pons_v2).

    Sumber: token info GMGN (cache 6j — 0 call baru bila token sudah pernah
    dipanggil cycle lain). None = info tak tersedia → fail-open: pemanggil
    memakai alasan prune lama. Non-launchpad / sudah migrasi → False.
    """
    _ck = f"{chain}:{token_address.lower()}"
    info = _cache_get("info", _ck, _INFO_TTL_S)
    if info is None:
        info = _run(["token", "info", "--chain", chain,
                     "--address", token_address, "--raw"])
        if info:
            _cache_put("info", _ck, info)
    if not info:
        return None
    if not str(info.get("launchpad_platform") or info.get("launchpad") or "").strip():
        return False                      # bukan launchpad → pool DEX normal
    if str(info.get("migrated_pool") or "").strip():
        return False                      # sudah migrasi → pool DEX ada
    return True                           # launchpad belum migrasi (bonding curve)


def karne_fields(enrich: dict) -> dict:
    """Konversi enrichment → field KARNE siap pakai (0/1/None)."""
    if not enrich:
        return {}
    f: dict = {}

    # LP_locked: locked_ratio > 0 dianggap locked (GMGN memberi rasio)
    lr = enrich.get("lp_locked_ratio")
    f["lp_locked"] = (1 if (lr is not None and lr > 0) else 0) if lr is not None else None

    # distribusi: suspicious/bundle rendah relatif sample = 1
    sampled = enrich.get("holder_sampled")
    susp = enrich.get("holder_suspicious")
    bl = enrich.get("holder_bundle_like")
    if sampled and susp is not None and bl is not None and sampled > 0:
        bad = susp + bl
        f["distribusi"] = 1 if (bad / sampled) < 0.10 else 0
    else:
        f["distribusi"] = None

    # dev_bersih: creator sudah close posisi + launch count kecil + bukan CTO serial
    lc = enrich.get("dev_launch_count")
    status = enrich.get("dev_creator_status")
    cto = enrich.get("cto_flag")
    renames = enrich.get("dev_twitter_renames")
    checks = []
    if status is not None:
        checks.append(1 if status == "creator_close" else 0)
    if lc is not None:
        checks.append(1 if lc <= 3 else 0)
    if cto is not None:
        checks.append(1 if cto == 0 else 0)
    if renames is not None:
        checks.append(1 if renames == 0 else 0)
    f["dev_bersih"] = (1 if sum(checks) >= len(checks) - 1 else 0) if checks else None

    # sosial>1w: twitter token count >= 2 (akun aktif dgn token ini) — aproksimasi
    tw = enrich.get("dev_twitter_tokens")
    f["sosial>1w"] = (1 if (tw is not None and tw >= 2) else 0) if tw is not None else None

    return f


def _f(v) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _gmgn_px(v) -> float | None:
    """Harga dari payload GMGN. GMGN kadang kirim {'price': '0.0174'} (dict)
    atau skalar langsung — tangani dua-duanya (K96)."""
    if isinstance(v, dict):
        return _f(v.get("price"))
    return _f(v)


def token_price_cached(token_address: str, chain: str = "robinhood"):
    """K96 — harga token dari cache GMGN info (0 call API). Return (px, ts).

    Sumber INDEPENDEN dari feed pool (DexScreener/Gecko). Kalau cache kosong /
    harga tidak ada → (None, ts) supaya pemanggil bisa fail-open.
    """
    try:
        ent = _cache_all().get(f"info|{chain}:{token_address.lower()}") or {}
    except Exception:
        return None, 0.0
    ts = _f(ent.get("ts")) or 0.0
    d = ent.get("data") or {}
    px = _gmgn_px(d.get("price")) if isinstance(d, dict) else None
    return px, ts


def _i(v) -> int | None:
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None
