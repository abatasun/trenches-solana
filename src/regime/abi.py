# -*- coding: utf-8 -*-
"""abi.py — helper ABI minimal (C2) untuk lane regime. TANPA web3/eth-utils.

Hanya yang dibutuhkan: selector 4-byte, pembacaan word, encode arg statis.
keccak256 dari pycryptodome (`Crypto.Hash.keccak`) — sudah terpasang.

Modul ini murni (tanpa I/O). Semua fungsi menolak masukan rusak dengan
`ValueError`, bukan mengembalikan nilai "kira-kira".
"""
from Crypto.Hash import keccak

__all__ = ["keccak256", "selector", "word", "uint_word", "int_word", "addr_word",
           "bytes32_word", "encode_uint", "encode_bytes32", "is_hex"]

_U256 = 2 ** 256


def keccak256(b):
    k = keccak.new(digest_bits=256)
    k.update(b)
    return k.digest()


def selector(sig):
    """`selector('slot0()')` -> '0x3850c7bd'."""
    return "0x" + keccak256(sig.encode()).hex()[:8]


def _norm(raw):
    if not isinstance(raw, str):
        raise ValueError(f"hex string diharapkan, dapat {type(raw).__name__}")
    h = raw[2:] if raw[:2].lower() == "0x" else raw
    if h == "":
        raise ValueError("balasan kosong (0x) — bukan data")
    try:
        bytes.fromhex(h)
    except ValueError as e:
        raise ValueError(f"bukan hex: {raw[:20]}…") from e
    return h.lower()


def word(raw, i):
    h = _norm(raw)
    s = 64 * i
    if len(h) < s + 64:
        raise ValueError(f"word {i} tidak ada (balasan {len(h)} char hex)")
    return h[s:s + 64]


def uint_word(raw, i):
    return int(word(raw, i), 16)


def int_word(raw, i):
    return int.from_bytes(bytes.fromhex(word(raw, i)), "big", signed=True)


def addr_word(raw, i):
    return "0x" + word(raw, i)[24:]


def bytes32_word(raw, i):
    return "0x" + word(raw, i)


def encode_uint(x):
    return format(int(x) % _U256, "064x")


def encode_bytes32(hexstr):
    h = _norm(hexstr)
    if len(h) != 64:
        raise ValueError(f"bytes32 harus 32 byte (64 hex), dapat {len(h)}")
    return h


def is_hex(s):
    try:
        _norm(s)
        return True
    except ValueError:
        return False
