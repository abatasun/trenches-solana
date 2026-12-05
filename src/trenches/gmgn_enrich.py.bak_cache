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
    info = _run(["token", "info", "--chain", chain, "--address", token_address, "--raw"])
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


def _i(v) -> int | None:
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None
