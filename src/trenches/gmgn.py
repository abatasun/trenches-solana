"""GMGN adapter — security & wallet intelligence via gmgn-cli (npm).

Data-source isolation: hanya modul ini yang boleh panggil gmgn-cli.
Machine murni — tidak tahu soal CLI/subprocess.

GMGN metrik yang paling berharga (hard-stop dari docs):
  - is_honeypot -> "yes" = discard
  - rug_ratio > 0.3 -> discard
  - sell_tax > 0.10 -> discard
  - top_10_holder_rate > 0.6 -> discard
  - renounced_mint (SOL) = false -> discard
  - renounced_freeze_account (SOL) = false -> discard

Metrik tambahan (smart money / insider):
  - smart_degen_count (~wallet tagged smart money)
  - renowned_count (KOL)
  - bundler_rate (bundle buy ratio)
  - rat_trader_amount_rate (insider ratio)

Tanpa gmgn-cli terinstall / tanpa key -> semua gate di-lewati.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# Load .env kalau ada (GMGN_API_KEY)
try:
    from dotenv import load_dotenv
    _ENV = Path(__file__).resolve().parent.parent.parent / ".env"
    load_dotenv(_ENV, override=False)
except Exception:  # pragma: no cover
    pass


@dataclass
class GmgnSecurity:
    """Hasil dari gmgn-cli token security — semua field None = tidak ada data (gate lewati)."""
    is_honeypot: bool | None = None
    rug_ratio: float | None = None
    sell_tax: float | None = None
    top10_holder_rate: float | None = None
    renounced_mint: bool | None = None  # SOL-specific
    renounced_freeze: bool | None = None  # SOL-specific
    smart_degen_count: int | None = None
    renowned_count: int | None = None
    bundler_rate: float | None = None
    rat_trader_rate: float | None = None
    wash_trading: bool | None = None
    raw: dict = field(default_factory=dict)  # full response utk debugging


def _gmgn_cmd() -> list[str]:
    """Resolve perintah gmgn-cli (Windows butuh .cmd).

    Returns list prefix: ['gmgn-cli'] atau ['C:\\...\\npm\\gmgn-cli.cmd'].
    """
    exe = shutil.which("gmgn-cli")
    if exe:
        return [exe]
    # Windows fallback: npm global .cmd
    cand = Path(os.environ.get("APPDATA", "")) / "npm" / "gmgn-cli.cmd"
    if cand.exists():
        return [str(cand)]
    return ["gmgn-cli"]


def _gmgn_available() -> bool:
    """Cek apakah gmgn-cli terinstall dan API key tersedia.

    Key bisa via env var GMGN_API_KEY ATAU config file gmgn-cli
    (~/.config/gmgn/.env — hasil `gmgn-cli config --apply <key>`).
    """
    gmgn_config = Path.home() / ".config" / "gmgn" / ".env"
    key = os.environ.get("GMGN_API_KEY")
    if not key and not gmgn_config.exists():
        return False
    # Quick check — coba gmgn-cli config --check
    try:
        r = subprocess.run(
            [*_gmgn_cmd(), "config", "--check"],
            capture_output=True, text=True, timeout=10,
        )
        return r.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False


def gmgn_security(token_address: str, chain: str = "sol") -> GmgnSecurity:
    """Ambil security info token dari GMGN CLI.

    Returns GmgnSecurity dengan semua field None kalau CLI tidak tersedia.
    """
    if not _gmgn_available():
        return GmgnSecurity()

    try:
        r = subprocess.run(
            [*_gmgn_cmd(), "token", "security", "--chain", chain, "--address", token_address],
            capture_output=True, text=True, timeout=30,
        )
        if r.returncode != 0:
            return GmgnSecurity()
        data = json.loads(r.stdout)
        # GMGN CLI mengembalikan data dalam wrapper
        payload = data if isinstance(data, dict) else {}
        # Coba unwrap common response structure
        inner = (
            payload.get("data")
            or payload.get("result")
            or payload
        )
        if not isinstance(inner, dict):
            return GmgnSecurity(raw=payload)

        def _bool(v) -> bool | None:
            if v is None:
                return None
            if isinstance(v, bool):
                return v
            if isinstance(v, str):
                return v.lower() in ("yes", "true", "1")
            return bool(v)

        def _float(v) -> float | None:
            if v is None:
                return None
            return float(v)

        def _int(v) -> int | None:
            if v is None:
                return None
            return int(v)

        return GmgnSecurity(
            is_honeypot=_bool(inner.get("is_honeypot")),
            rug_ratio=_float(inner.get("rug_ratio")),
            sell_tax=_float(inner.get("sell_tax")),
            top10_holder_rate=_float(inner.get("top_10_holder_rate")),
            renounced_mint=_bool(inner.get("renounced_mint")),
            renounced_freeze=_bool(inner.get("renounced_freeze_account")),
            smart_degen_count=_int(inner.get("smart_degen_count")),
            renowned_count=_int(inner.get("renowned_count")),
            bundler_rate=_float(inner.get("bundler_rate")),
            rat_trader_rate=_float(inner.get("rat_trader_amount_rate")),
            wash_trading=_bool(inner.get("is_wash_trading")),
            raw=inner,
        )
    except (json.JSONDecodeError, subprocess.TimeoutExpired, OSError) as e:
        return GmgnSecurity(raw={"error": str(e)})


@dataclass
class SmartMoneyTrade:
    """Satu trade smart money dari GMGN feed."""
    side: str  # buy / sell
    token_address: str
    token_symbol: str
    amount_usd: float
    timestamp: int
    maker: str


def gmgn_smartmoney_feed(chain: str = "sol", limit: int = 100) -> list[SmartMoneyTrade]:
    """Ambil trade smart money terbaru dari GMGN.

    Returns list SmartMoneyTrade. Kosong kalau CLI tidak tersedia / gagal.
    """
    if not _gmgn_available():
        return []
    try:
        r = subprocess.run(
            [*_gmgn_cmd(), "track", "smartmoney", "--chain", chain],
            capture_output=True, text=True, timeout=30,
        )
        if r.returncode != 0:
            return []
        data = json.loads(r.stdout)
        lst = data.get("list") or []
        trades = []
        for t in lst:
            if not isinstance(t, dict):
                continue
            tok = t.get("base_token") or {}
            trades.append(SmartMoneyTrade(
                side=t.get("side", ""),
                token_address=t.get("base_address", ""),
                token_symbol=tok.get("symbol", ""),
                amount_usd=float(t.get("amount_usd") or 0),
                timestamp=int(t.get("timestamp") or 0),
                maker=t.get("maker", ""),
            ))
        return trades
    except (json.JSONDecodeError, subprocess.TimeoutExpired, OSError) as e:
        return []