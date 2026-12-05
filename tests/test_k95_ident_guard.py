# -*- coding: utf-8 -*-
"""K95 (05/10) — guard identitas token (poolId V4 / alamat pool ≠ token).

LATAR: `data/robinhood_pools/*.csv` dipakai engine sebagai daftar token
(`tok = f.stem`). Isinya cache kline POOL: 28 file bernama poolId V4
(bytes32 = 0x+64 hex) dan 19 bernama alamat pool → lahir 45 state "ghost"
(token == pool_address) yang tak akan pernah bisa entry. Ini 48% skip
lane D_MIGRATED selama 7 hari (K24 ghost 67x).

Desain yang diuji:
  • is_token_ident() — hanya alamat EVM 20-byte (0x + 40 hex) yang lolos.
  • filter_token_idents() — saat memuat discovery persisten: buang entri
    non-alamat DAN placeholder pool-as-token (meta['pool'] == token).
  • kabelnya benar-benar dipakai di engine (source-scan, pola K71e/F).

Semua fixture deterministik: tanpa network, tanpa state produksi.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import regime.engine as engine

# ── bahan produksi nyata (diambil dari 45 ghost di lapangan) ──
POOLID_V4 = "0x04263541986025755033c507d2c02863354abe64236878f3455b7d72ad9cce27"  # 66 char
POOL_ADDR = "0x0d389c0c2e7e1bedb57fb7eb1331cd86067d85b0"                          # alamat pool (bukan token)
TOKEN_OK = "0x5fc5360d0400a0fd4f2a0c1c2b3d4e5f60718293"                           # alamat token normal


# ─────────── is_token_ident ───────────
def test_accepts_evm_address_20_byte():
    assert engine.is_token_ident(TOKEN_OK) is True
    assert engine.is_token_ident(POOL_ADDR) is True      # bentuknya alamat valid


def test_accepts_uppercase_hex_and_0X_prefix():
    assert engine.is_token_ident("0xABCDEF0123456789ABCDEF0123456789ABCDEF01") is True
    assert engine.is_token_ident("0Xabcdef0123456789abcdef0123456789abcdef01") is True


def test_rejects_v4_poolid_and_other_shapes():
    assert engine.is_token_ident(POOLID_V4) is False      # poolId bytes32 → 66 char
    assert engine.is_token_ident("") is False
    assert engine.is_token_ident(None) is False
    assert engine.is_token_ident("0x") is False
    assert engine.is_token_ident(TOKEN_OK[:-1]) is False  # 41 char
    assert engine.is_token_ident(TOKEN_OK + "0") is False  # 43 char
    assert engine.is_token_ident(TOKEN_OK[2:]) is False   # tanpa 0x
    assert engine.is_token_ident("0x" + "z" * 40) is False  # bukan hex
    assert engine.is_token_ident("42") is False


# ─────────── filter_token_idents ───────────
def test_filter_drops_poolid_and_placeholder_keeps_real_tokens():
    data = {
        POOLID_V4: {"symbol": "0x042635", "pool": POOLID_V4},        # poolId-as-token
        POOL_ADDR: {"symbol": "0x0d389c", "pool": POOL_ADDR},        # pool-as-token (placeholder)
        TOKEN_OK: {"symbol": "USDG", "pool": "robinhood_0xabc123"},  # token nyata
        "0x" + "a1" * 20: {"symbol": "OK2", "pool": "robinhood_0xdef"},  # token nyata
    }
    clean, dropped = engine.filter_token_idents(data)
    assert set(clean) == {TOKEN_OK, "0x" + "a1" * 20}
    assert set(dropped) == {POOLID_V4, POOL_ADDR}
    assert clean[TOKEN_OK]["symbol"] == "USDG"


def test_filter_is_case_insensitive_on_pool_match():
    d = {TOKEN_OK.upper().replace("0X", "0x"): {"symbol": "X", "pool": TOKEN_OK.upper()}}
    clean, dropped = engine.filter_token_idents(d)
    assert clean == {} and len(dropped) == 1


def test_filter_fail_open_on_junk():
    assert engine.filter_token_idents(None) == ({}, [])
    assert engine.filter_token_idents({}) == ({}, [])
    clean, dropped = engine.filter_token_idents({"0x" + "b" * 40: "bukan-dict"})
    assert len(clean) == 1 and dropped == []


def test_filter_keeps_entry_without_pool_key():
    clean, dropped = engine.filter_token_idents({TOKEN_OK: {"symbol": "S"}})
    assert list(clean) == [TOKEN_OK] and dropped == []


# ─────────── kabelnya benar-benar dipakai (source-scan) ───────────
def test_engine_wires_the_guard():
    src = Path(engine.__file__).read_text(encoding="utf-8")
    assert "K95" in src
    assert "if not is_token_ident(tok):" in src          # loop CSV robinhood_pools
    assert "filter_token_idents(_raw_disc)" in src       # muat discovery persisten
