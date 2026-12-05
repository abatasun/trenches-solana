# -*- coding: utf-8 -*-
"""[10/10] Tes journal_suspects sidecar-aware — fixture deterministik.

Bug yang dicegah: Σ `usd` as-written mencampur phantom (0x385f4f) sebagai profit.
Kontrak: total selalu dua kolom (as-written vs usd_real) dan baris yang
dikoreksi sidecar ditandai; bukan menimpa nilai mentah.
"""
from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"

PHANTOM_TS = 1791525401
PHANTOM_TOK = "0x385f4f8ae47651aa"
PHANTOM_SYM = "JUNK"
PHANTOM_USD = 235154.19


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def js():
    return _load("journal_suspects_t", TOOLS / "journal_suspects.py")


def _write(p: Path, rows):
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    return p


def _row(ts, tok, sym, px, pct, usd, kind="SELL"):
    return {"ts": ts, "token": tok, "symbol": sym, "event_kind": kind,
            "price": px, "outcome_pct": pct, "usd": usd, "regime": "C_POSTPUMP"}


def test_phantom_dikeluarkan_dari_usd_real(js, tmp_path):
    """Jurnal: baris normal + 5 baris pra-phantom + 1 baris phantom (dikoreksi sidecar).

    Pra-baris diperlukan karena flag >Nx median butuh >=5 riwayat token.
    """
    jp = tmp_path / "j.csv"
    rows = [_row(1000 + i, "0xaaaa", "NORM", 1.0 + i * 0.01, 2.0, 20.0) for i in range(4)]
    rows += [_row(2000, "0xbbbb", "NORM2", 1.0, 3.0, 30.0)]
    rows += [_row(3000 + i, PHANTOM_TOK, PHANTOM_SYM, 1.0, 0.0, 0.0) for i in range(5)]
    rows += [_row(PHANTOM_TS, PHANTOM_TOK, PHANTOM_SYM, 9.9e9, 23515.4, PHANTOM_USD)]
    _write(jp, rows)

    corr = {(PHANTOM_TS, PHANTOM_TOK[:16].lower()): 0.0}
    d = js.scan(str(jp), corr=corr)

    assert d["n_sell"] == 11
    assert round(d["total"], 2) == round(20 * 4 + 30 + PHANTOM_USD, 2)   # as-written
    assert round(d["total_real"], 2) == 110.0                            # otoritatif
    assert d["n_corrected"] == 1
    flagged = [f for f in d["flagged"] if f["token"] == PHANTOM_TOK]
    assert flagged and flagged[0]["corrected"] is True
    assert flagged[0]["usd_real"] == 0.0


def test_tanpa_sidecar_angka_as_written_utuh(js, tmp_path):
    """Fail-safe: sidecar kosong -> usd_real == as-written (jangan menimpa)."""
    jp = tmp_path / "j2.csv"
    _write(jp, [_row(3000, "0xcccc", "N", 1.0, 5.0, 50.0),
                _row(3001, "0xcccc", "N", 1.05, -5.0, -50.0)])
    d = js.scan(str(jp), corr={})
    assert d["total"] == d["total_real"] == 0.0
    assert d["n_corrected"] == 0


def test_jurnal_live_konsisten_dengan_sidecar(js):
    """Integrasi: jurnal nyata ada; Σ usd_real <= Σ as-written (phantom dibuang)."""
    live = ROOT / "logs" / "regime_journal.csv"
    if not live.exists():
        pytest.skip("jurnal live tidak ada")
    d = js.scan(str(live))
    assert d["n_sell"] > 0
    assert d["total_real"] <= d["total"]
