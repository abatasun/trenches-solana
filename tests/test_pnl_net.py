# -*- coding: utf-8 -*-
"""[10/10] Tes pnl_net — neto = bruto − biaya; sidecar-aware; fallback terhitung.

Kontrak: kolom jurnal `usd` = BRUTO. Neto wajib = usd_real − capital×(ec+xc)/100.
Baris tanpa ec/xc memakai fallback 3,5% dan dihitung terpisah (transparan).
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


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def pn():
    return _load("pnl_net_t", TOOLS / "pnl_net.py")


def _row(ts, usd, ec="", xc="", pct=5.0, kind="SELL", tok="0xaaaa"):
    return {"ts": ts, "token": tok, "symbol": "T", "regime": "C_POSTPUMP",
            "event_kind": kind, "price": "1.0", "usd": usd,
            "outcome_pct": pct, "entry_cost_pct": ec, "exit_cost_pct": xc}


def _write(p, rows):
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    return p


def test_neto_mengurangi_biaya_ec_plus_xc(pn, tmp_path):
    jp = _write(tmp_path / "a.csv", [_row(1000, +100.0, ec="2.0", xc="1.5")])
    d = pn.scan(str(jp), corr={})
    assert d["n"] == 1
    assert d["gross"] == 100.0
    assert d["cost"] == pytest.approx(35.0)      # 1000 × 3,5%
    assert d["net"] == pytest.approx(65.0)
    assert d["n_fallback"] == 0


def test_fallback_terhitung_terpisah(pn, tmp_path):
    jp = _write(tmp_path / "b.csv", [_row(2000, +100.0)])
    d = pn.scan(str(jp), corr={})
    assert d["cost"] == pytest.approx(35.0)      # fallback 3,5%
    assert d["n_fallback"] == 1


def test_biaya_tidak_dihitung_dua_kali(pn, tmp_path):
    """ec saja atau xc saja tetap dijumlah (bukan fallback)."""
    jp = _write(tmp_path / "c.csv", [_row(3000, 0.0, ec="1.0", xc="")])
    d = pn.scan(str(jp), corr={})
    assert d["cost"] == pytest.approx(10.0)
    assert d["n_fallback"] == 0


def test_buy_dan_outlier_diabaikan(pn, tmp_path):
    jp = _write(tmp_path / "d.csv", [
        _row(4000, 1000.0, kind="BUY", pct=""),
        _row(4001, 50000.0, pct=65445.0, ec="1.0"),   # outlier K71e
        _row(4002, +10.0, ec="2.0", xc="1.0"),
    ])
    d = pn.scan(str(jp), corr={})
    assert d["n"] == 1
    assert d["gross"] == 10.0


def test_sell_tanpa_outcome_dihitung_cacat(pn, tmp_path):
    """SELL tanpa outcome_pct (FAMI $0) → cacat: keluar dari Σ, tidak biayai."""
    jp = _write(tmp_path / "g.csv", [
        _row(5000, 0.0, ec="0.32", xc="1.05", pct=""),
        _row(5001, +100.0, ec="2.0", xc="1.0"),
    ])
    d = pn.scan(str(jp), corr={})
    assert d["n"] == 1
    assert d["n_degenerate"] == 1
    assert d["cost"] == pytest.approx(30.0)   # hanya baris sehat


def test_outlier_k71e_dilewati(pn, tmp_path):
    """|outcome_pct| > 10000 = korupsi (K71e) → tidak dihitung sama sekali."""
    jp = _write(tmp_path / "e.csv", [
        _row(PHANTOM_TS, 235154.19, ec="1.0", xc="1.0", pct=23515.0, tok=PHANTOM_TOK)])
    d = pn.scan(str(jp), corr={})
    assert d["n"] == 0
    assert d["gross"] == 0.0 and d["net"] == 0.0


def test_sidecar_baris_normal_dinolin(pn, tmp_path):
    """Baris (bukan outlier) yang dikoreksi sidecar → neto = −biaya saja."""
    jp = _write(tmp_path / "f.csv", [
        _row(PHANTOM_TS, 9000.0, ec="1.0", xc="1.0", pct=900.0, tok=PHANTOM_TOK)])
    corr = {(PHANTOM_TS, PHANTOM_TOK[:16].lower()): 0.0}
    d = pn.scan(str(jp), corr=corr)
    assert d["n"] == 1
    assert d["gross"] == 0.0
    assert d["net"] == pytest.approx(-20.0)
