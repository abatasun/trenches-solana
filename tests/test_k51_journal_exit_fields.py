# -*- coding: utf-8 -*-
"""K51 test — instrumentasi journal: kolom perilaku on-chain saat exit.

3 kolom baru: holders_at_exit, liq_ratio_exit, vol_ratio_exit (SELL only).
Header migration aman: baris lama tetap valid dgn kolom kosong.
Test pakai CSV nyata via tmp_path + monkeypatch engine.JOURNAL (aturan skill).
"""
import csv
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.base import Event


@pytest.fixture()
def journal(tmp_path, monkeypatch):
    """JOURNAL di tmp_path + header baru — init jalan sendiri saat write."""
    jp = tmp_path / "regime_journal.csv"
    monkeypatch.setattr(engine, "JOURNAL", jp)
    monkeypatch.setattr(engine, "_OPEN_BY_TOKEN", {})
    return jp


def test_sell_row_has_k51_columns(journal):
    """SELL → kolom holders_at_exit/liq_ratio_exit/vol_ratio_exit terisi."""
    engine._journal_init()
    buy_ev = Event(kind="BUY", price=1.0, usd=1000.0, msg="entry", regime="C_POSTPUMP")
    engine._journal_write("0xabc", "TEST", "C_POSTPUMP", buy_ev, ctx={})
    ev = Event(kind="SELL", price=1.2, usd=200.0, msg="trailing", regime="C_POSTPUMP",
               outcome_pct=20.0, ctx={"holders_at_exit": 1500,
                                      "liq_ratio_exit": 0.72,
                                      "vol_ratio_exit": 0.65})
    engine._journal_write("0xabc", "TEST", "C_POSTPUMP", ev, ctx=ev.ctx)
    rows = list(csv.DictReader(open(journal, encoding="utf-8-sig", errors="ignore")))
    assert len(rows) == 2  # BUY + SELL
    r = rows[-1]
    assert r["holders_at_exit"] == "1500"
    assert r["liq_ratio_exit"] == "0.72"
    assert r["vol_ratio_exit"] == "0.65"


def test_buy_row_k51_columns_empty(journal):
    """BUY → kolom K51 kosong (hanya relevan saat exit)."""
    engine._journal_init()
    ev = Event(kind="BUY", price=1.0, usd=1000.0, msg="entry", regime="C_POSTPUMP",
               ctx={"retrace_pct": 35.0})
    engine._journal_write("0xabc", "TEST", "C_POSTPUMP", ev, ctx=ev.ctx)
    rows = list(csv.DictReader(open(journal, encoding="utf-8-sig", errors="ignore")))
    assert rows[0]["holders_at_exit"] == ""
    assert rows[0]["liq_ratio_exit"] == ""


def test_header_migration_appends_columns(tmp_path, monkeypatch):
    """Journal lama (header executor_regime) → migrasi tambah 3 kolom K51."""
    jp = tmp_path / "regime_journal.csv"
    old_hdr = ["ts", "token", "symbol", "regime", "event_kind", "price", "usd",
               "outcome_pct", "msg", "holders_delta", "lower_high_count",
               "absorb_bars", "retrace_pct", "vol_ratio", "mcap_usd",
               "entry_cost_pct", "exit_cost_pct", "bars_to_mfe", "mfe_pct",
               "executor_regime"]
    with open(jp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(old_hdr)
        w.writerow(["1", "0xabc", "T", "C_POSTPUMP", "BUY", "1.0", "1000", "",
                    "entry", "", "", "", "", "", "", "", "", "", "", "C_POSTPUMP"])
    monkeypatch.setattr(engine, "JOURNAL", jp)
    monkeypatch.setattr(engine, "_OPEN_BY_TOKEN", {})
    engine._journal_init()
    rows = list(csv.DictReader(open(jp, encoding="utf-8-sig", errors="ignore")))
    assert "holders_at_exit" in rows[0]
    assert "liq_ratio_exit" in rows[0]
    assert "vol_ratio_exit" in rows[0]
    assert len(rows) == 1  # baris lama tidak hilang


def test_new_journal_has_k51_header(journal):
    """Journal fresh → header langsung mengandung kolom K51."""
    engine._journal_init()
    hdr = open(journal, encoding="utf-8").readline()
    assert "holders_at_exit" in hdr
    assert "liq_ratio_exit" in hdr
    assert "vol_ratio_exit" in hdr


def test_journal_guard_unaffected(journal):
    """K6 guard tetap menolak SELL tanpa BUY (tidak rusak oleh perubahan kolom)."""
    engine._journal_init()
    ev = Event(kind="SELL", price=1.0, usd=0.0, msg="phantom", regime="C_POSTPUMP",
               outcome_pct=-10.0)
    engine._journal_write("0xphantom", "PHANTOM", "C_POSTPUMP", ev, ctx={})
    rows = list(csv.DictReader(open(journal, encoding="utf-8-sig", errors="ignore")))
    assert len(rows) == 0, "SELL phantom harus ditolak"
