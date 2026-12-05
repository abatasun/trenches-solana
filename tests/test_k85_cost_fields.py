# -*- coding: utf-8 -*-
"""FIX-A test (12/10) — baris SELL jalur K85 wajib bawa biaya all-in (ec/xc).

Latar: blok biaya ctx (entry_cost_pct saat BUY, exit_cost_pct saat SELL) hanya
ada di main loop. Thread K85 (_k85_watch_loop) menulis jurnal sendiri → 18/57
SELL 7 hari kosong ec/xc, 16 di antaranya msg "K85 real-time", sehingga
pnl_net.py memaksa FALLBACK_RT_PCT=3,5% (NET salah).

Kontrak: _cost_ctx_extra(pos, st, cfg, outcome) + wiring di loop K85.
"""
import csv
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from regime import engine
from regime.base import Event

CFG = types.SimpleNamespace(capital_usd=1000.0)


def _pos(entry_cost_pct=2.5, price=1.0, peak=1.5):
    return types.SimpleNamespace(entry_cost_pct=entry_cost_pct, price=price, trail_peak=peak)


def _st(liquidity_usd=50_000.0):
    return types.SimpleNamespace(liquidity_usd=liquidity_usd)


def test_ec_xc_terisi_untuk_exit_k85():
    """pos punya entry_cost_pct + liq ada → ec ikut pos, xc dari estimate_cost_pct."""
    d = engine._cost_ctx_extra(_pos(entry_cost_pct=2.5), _st(50_000.0), CFG, outcome_pct=-12.0)
    exp_xc = round(engine.estimate_cost_pct(1000.0 * (1 - 0.12), 50_000.0), 2)
    assert d["entry_cost_pct"] == 2.5
    assert d["exit_cost_pct"] == exp_xc
    # 0,3% fee + impact 880/50000 = 1,76%
    assert d["exit_cost_pct"] == pytest.approx(0.3 + 880.0 / 50_000.0 * 100, abs=0.01)


def test_ec_kosong_bila_pos_tidak_punya_biaya_entry():
    """pos legacy tanpa entry_cost_pct → key tidak dikarang (jangan ngarang angka)."""
    d = engine._cost_ctx_extra(_pos(entry_cost_pct=None), _st(), CFG, outcome_pct=5.0)
    assert "entry_cost_pct" not in d
    assert "exit_cost_pct" in d


def test_xc_kosong_bila_liquidity_nol():
    """liq 0 (baris cacat) → xc dilewati, ec tetap ada, tidak ada ZeroDivision."""
    d = engine._cost_ctx_extra(_pos(entry_cost_pct=3.0), _st(0.0), CFG, outcome_pct=0.0)
    assert d == {"entry_cost_pct": 3.0}


def test_outcome_none_dianggap_nol():
    """outcome None (pos.price falsy) tidak boleh bikin exception."""
    d = engine._cost_ctx_extra(_pos(entry_cost_pct=1.0), _st(20_000.0), CFG, outcome_pct=None)
    assert d["exit_cost_pct"] == pytest.approx(0.3 + 1000.0 / 20_000.0 * 100, abs=0.01)


def test_wiring_loop_k85_memanggil_helper():
    """Guard anti-regresi: loop K85 wajib memanggil helper (kalau di-refactor lepas)."""
    src = open(os.path.join(os.path.dirname(__file__), "..", "src", "regime", "engine.py"),
               encoding="utf-8").read()
    i = src.index("def _k85_watch_loop")
    body = src[i:]
    assert "_cost_ctx_extra(pos, st, cfg, outcome)" in body
    # harus dipanggil SEBELUM tulis jurnal di loop itu
    assert body.index("_cost_ctx_extra(pos, st, cfg, outcome)") < body.index("_journal_write(token16")


def test_baris_jurnal_k85_punya_ec_xc(tmp_path, monkeypatch):
    """End-to-end: ctx hasil helper + _journal_write → kolom CSV terisi."""
    jp = tmp_path / "regime_journal.csv"
    monkeypatch.setattr(engine, "JOURNAL", jp)
    monkeypatch.setattr(engine, "_OPEN_BY_TOKEN", {})
    engine._journal_init()
    pos = _pos(entry_cost_pct=4.2)
    ctx = {"exit_mode": "k85_live", "k85_tracked": True}
    ctx.update(engine._cost_ctx_extra(pos, _st(30_000.0), CFG, outcome_pct=-15.0))
    ev = Event(kind="SELL", price=0.85, usd=-150.0, regime="D_MIGRATED", outcome_pct=-15.0,
               msg="K85 real-time SL: live $0.85 ≤ SL $0.9 (intra-bar crash)", ctx=ctx)
    engine._journal_write("0xabc123456789ab", "TEST", "D_MIGRATED", ev, ctx=ctx, cfg=CFG)
    rows = list(csv.DictReader(open(jp, encoding="utf-8-sig", errors="ignore")))
    assert len(rows) == 1
    assert rows[0]["entry_cost_pct"] == "4.2"
    assert rows[0]["exit_cost_pct"] != ""
    # konsumen wajib: pnl_net tidak lagi jatuh ke fallback untuk baris ini
    from tools.pnl_net import cost_pct_of
    cp, fb = cost_pct_of(rows[0])
    assert fb is False
    assert cp == pytest.approx(4.2 + float(rows[0]["exit_cost_pct"]), abs=0.01)
