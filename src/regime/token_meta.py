# -*- coding: utf-8 -*-
"""token_meta.py — metadata token 4663 dari rantai (C2): decimals + symbol + cache.

Temuan nyata yang menentukan desain ini:
  * sebagian token 4663 memakai `symbol()` bertipe **bytes32** (non-standar) → decode tangguh;
  * `decimals()` ke alamat non-ERC20 (native `0x0`) mengembalikan **0x kosong**;
  * `decimals() == 0` harus DITOLAK (money.validate_decimals) — bukan dibaca sebagai
    "0 desimal", karena itu menyembunyikan salah skala (harga bisa meleset 10^18).

Cache JSON ditulis atomik (tmp + replace) supaya pembaca lain tidak melihat file separuh.
"""
import json
import os
import time
from dataclasses import asdict, dataclass, field
from typing import Optional

from regime import money
from regime.abi import selector

DEFAULT_CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "logs", "regime_token_meta.json")
DEFAULT_TTL_S = 86400.0

SEL_DECIMALS = selector("decimals()")
SEL_SYMBOL = selector("symbol()")
SEL_NAME = selector("name()")


@dataclass
class TokenMeta:
    address: str
    decimals: int
    symbol: Optional[str] = None
    name: Optional[str] = None
    source: str = "onchain"
    ts: float = 0.0
    extra: dict = field(default_factory=dict)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        return cls(address=str(d["address"]).lower(), decimals=int(d["decimals"]),
                   symbol=d.get("symbol"), name=d.get("name"),
                   source=d.get("source") or "onchain", ts=float(d.get("ts") or 0.0),
                   extra=dict(d.get("extra") or {}))


def decode_string_result(raw):
    """Decode hasil `symbol()`/`name()`. Tahan 3 bentuk; gagal -> None (JANGAN crash).

    1. string ABI dinamis (offset=0x20 + panjang + data)
    2. bytes32 kanan-padded (banyak token 4663)
    3. kosong / sampah / non-UTF8 -> None
    """
    if not isinstance(raw, str):
        return None
    h = raw[2:] if raw[:2].lower() == "0x" else raw
    if not h:
        return None
    try:
        b = bytes.fromhex(h)
    except ValueError:
        return None
    if len(b) < 32:
        return None
    out = None
    if len(b) >= 64:
        off = int.from_bytes(b[:32], "big")
        if off == 32:
            ln = int.from_bytes(b[32:64], "big")
            if 0 < ln <= len(b) - 64:
                out = b[64:64 + ln]
        if out is None:
            out = b[:32]
    else:
        out = b[:32]
    out = out.rstrip(b"\x00")
    if not out:
        return None
    try:
        s = out.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if "\x00" in s or not s.isprintable() or not s.strip():
        return None
    return s[:128]


def fetch_decimals(view, addr):
    """decimals() → int (1..36). Balasan kosong / nilai di luar rentang = ValueError."""
    raw = view.eth_call(addr, SEL_DECIMALS)
    h = (raw or "")[2:]
    if len(h) < 64:
        return money.validate_decimals(int(h or "0")) if h == "0" else _bad(h)
    return money.validate_decimals(int(h[:64], 16))


def _bad(h):
    raise ValueError(f"decimals(): balasan kosong/rusak ({len(h)} char hex) — bukan ERC20?")


def fetch_symbol(view, addr):
    """symbol() → str | None. Kegagalan RPC TIDAK boleh melempar (metadata opsional)."""
    try:
        return decode_string_result(view.eth_call(addr, SEL_SYMBOL))
    except Exception:                                            # noqa: BLE001
        return None


def fetch_name(view, addr):
    try:
        return decode_string_result(view.eth_call(addr, SEL_NAME))
    except Exception:                                            # noqa: BLE001
        return None


class TokenMetaCache:
    """Cache metadata (default logs/regime_token_meta.json) + TTL."""

    def __init__(self, path=DEFAULT_CACHE, ttl_s=DEFAULT_TTL_S, clock=time.time):
        self.path = path
        self.ttl_s = float(ttl_s)
        self.clock = clock
        self._d = self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                j = json.load(f)
            toks = j.get("tokens") or {}
            return {str(k).lower(): TokenMeta.from_dict(v) for k, v in toks.items()}
        except (OSError, ValueError, KeyError, TypeError):
            return {}

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = f"{self.path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "tokens": {k: v.to_dict() for k, v in self._d.items()}},
                      f, indent=1, sort_keys=True)
        os.replace(tmp, self.path)

    def get(self, addr):
        m = self._d.get(str(addr).lower())
        if m is None:
            return None
        if (self.clock() - float(m.ts or 0.0)) > self.ttl_s:
            return None
        return m

    def put(self, meta):
        m = meta if isinstance(meta, TokenMeta) else TokenMeta.from_dict(meta)
        self._d[m.address.lower()] = m
        try:
            self.save()
        except OSError:
            pass
        return m

    def entries(self):
        return dict(self._d)


def fetch_token_meta(view, addr, cache=None):
    """decimals + symbol (+ name) dari rantai, dengan cache opsional."""
    a = str(addr).lower()
    if cache is not None:
        hit = cache.get(a)
        if hit is not None:
            return hit
    dec = fetch_decimals(view, a)                    # ValueError bila rusak -> fail-closed
    # Sengaja HANYA decimals + symbol: satu panggilan lebih sedikit per token
    # (tick-loop 4663 sensitif ke latensi). `name` dibiarkan None.
    meta = TokenMeta(address=a, decimals=dec, symbol=fetch_symbol(view, a),
                     name=None, source="onchain",
                     ts=(cache.clock() if cache is not None else time.time()))
    if cache is not None:
        cache.put(meta)
    return meta
