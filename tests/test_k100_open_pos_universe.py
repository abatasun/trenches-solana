# -*- coding: utf-8 -*-
"""K100 test (14/10) — posisi terbuka wajib selalu di universe (anti-zombie).

Latar: 4 posisi open (GOOGL[SM]/AI/KUDO/PROLOGUE) hilang dari discovery
universe setelah restart — feed discovery/SM berhenti melapor token itu,
persistensi K14 hanya melindungi discovery, bukan token ber-posisi.
Akibatnya exit (trail/TP/SL/time-stop) tidak pernah diproses (state beku
23-131 jam) dan posisi tidak masuk registry K85.

Kontrak: `_k100_open_position_universe(state_dir=None)` murni — pindai
state files dgn `strategy_pos` terbuka → {token: {"symbol","pool"}}.
Defensif: file corrupt / nama bukan token 20-byte / dir hilang → skip.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from regime import engine

TOK_A = "0x2e0847e8910a9732eb3fb1bb4b70a580adad4fe3"   # punya posisi
TOK_B = "0x2e8c31162b855a2ffa90f6f8634643ad6f111e18"   # tanpa posisi
POOL_A = "0xaaaa000000000000000000000000000000000001"


def _write_state(sd, tok, *, symbol="AAA", pool=None, pos=None):
    d = {"token": tok, "symbol": symbol, "pool_address": pool or tok,
         "strategy_pos": pos}
    (sd / f"{tok}.json").write_text(json.dumps(d), encoding="utf-8")


@pytest.fixture
def sd(tmp_path):
    d = tmp_path / "regime_state"
    d.mkdir()
    return d


def test_scan_mengembalikan_posisi_terbuka_dengan_meta(sd):
    _write_state(sd, TOK_A, symbol="GOOGL[SM]", pool=POOL_A,
                 pos={"price": 348.86, "ts": 1791489600})
    _write_state(sd, TOK_B, symbol="AI[SM]", pos=None)
    out = engine._k100_open_position_universe(state_dir=str(sd))
    assert TOK_A in out and TOK_B not in out
    assert out[TOK_A]["symbol"] == "GOOGL[SM]"
    assert out[TOK_A]["pool"] == POOL_A


def test_scan_menolak_nama_bukan_token(sd):
    bad = "0x" + "ab" * 32            # 66-hex = poolId V4, bukan token
    _write_state(sd, bad, symbol="GHOST", pos={"price": 1.0})
    out = engine._k100_open_position_universe(state_dir=str(sd))
    assert bad not in out


def test_scan_tahan_file_corrupt(sd):
    _write_state(sd, TOK_A, symbol="OK", pos={"price": 1.0})
    (sd / "rusak.json").write_text("{not json", encoding="utf-8")
    out = engine._k100_open_position_universe(state_dir=str(sd))
    assert out == {TOK_A: {"symbol": "OK", "pool": TOK_A}}


def test_scan_dir_hilang_atau_kosong(sd):
    assert engine._k100_open_position_universe(state_dir=str(sd / "tidakada")) == {}
    assert engine._k100_open_position_universe(state_dir=str(sd)) == {}


def test_shadow_only_tidak_dihitung(sd):
    """Posisi SHADOW bukan posisi nyata — tidak boleh inject jalur exit."""
    _write_state(sd, TOK_A, symbol="SH", pos=None)
    (sd / f"{TOK_A}.json").unlink()
    d = {"token": TOK_A, "symbol": "SH", "pool_address": TOK_A,
         "strategy_pos": None, "shadow_pos": {"price": 1.0}}
    (sd / f"{TOK_A}.json").write_text(json.dumps(d), encoding="utf-8")
    out = engine._k100_open_position_universe(state_dir=str(sd))
    assert TOK_A not in out


def test_inject_menambah_yang_hilang_tanpa_menimpa_meta(sd):
    """Universe yang sudah punya token (meta discovery) JANGAN ditimpa."""
    _write_state(sd, TOK_A, symbol="BARU", pool=POOL_A, pos={"price": 1.0})
    universe = {TOK_A: {"symbol": "LAMA", "pool": "0x" + "bb" * 20}}
    injected = engine._k100_inject_open_positions(universe, state_dir=str(sd))
    assert injected == []                     # TOK_A sudah di universe
    assert universe[TOK_A]["symbol"] == "LAMA"  # meta asli utuh


def test_inject_mengembalikan_daftar_token_baru(sd):
    _write_state(sd, TOK_A, symbol="ZUM", pool=POOL_A, pos={"price": 1.0})
    universe = {}
    injected = engine._k100_inject_open_positions(universe, state_dir=str(sd))
    assert injected == [TOK_A]
    assert universe[TOK_A] == {"symbol": "ZUM", "pool": POOL_A}
