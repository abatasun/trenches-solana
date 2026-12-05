# -*- coding: utf-8 -*-
"""K54c test — kolom usd journal SELL konsisten dgn outcome (capital × outcome%).

Bug: K13b meng-overwrite ev.outcome_pct dgn live px TAPI ev.usd tetap dari
harga bar → 66/219 SELL mismatch. Live-SL exit juga mengirim usd=0.0.
Fix: recalculate usd di K13b + jaminan di _journal_write.
"""
import csv
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.base import Event


class _Cfg:
    capital_usd = 1000.0


@pytest.fixture()
def journal(tmp_path, monkeypatch):
    jp = tmp_path / "regime_journal.csv"
    monkeypatch.setattr(engine, "JOURNAL", jp)
    monkeypatch.setattr(engine, "_OPEN_BY_TOKEN", {})
    return jp


def test_sell_usd_zero_recaculated(journal):
    """Live-SL exit (usd=0.0) → usd di-recalculate = capital × outcome%."""
    engine._journal_init()
    engine._journal_write("0xabc", "T", "C_POSTPUMP",
                          Event(kind="BUY", price=1.0, usd=1000.0, msg="e",
                                regime="C_POSTPUMP"), cfg=_Cfg())
    ev = Event(kind="SELL", price=0.5, usd=0.0, msg="SL live-check",
               regime="C_POSTPUMP", outcome_pct=-50.0)
    engine._journal_write("0xabc", "T", "C_POSTPUMP", ev, cfg=_Cfg())
    rows = list(csv.DictReader(open(journal, encoding="utf-8-sig", errors="ignore")))
    sell = [r for r in rows if r["event_kind"] == "SELL"][-1]
    assert sell["usd"] == "-500.00"
    assert sell["outcome_pct"] == "-50.00"


def test_sell_usd_mismatch_corrected(journal):
    """usd dari harga BAR (-200) tapi outcome live -49.53% → usd dikoreksi -495.30."""
    engine._journal_init()
    engine._journal_write("0xabc", "T", "D_MIGRATED",
                          Event(kind="BUY", price=1.0, usd=1000.0, msg="e",
                                regime="D_MIGRATED"), cfg=_Cfg())
    ev = Event(kind="SELL", price=0.5, usd=-200.0, msg="SL",
               regime="D_MIGRATED", outcome_pct=-49.53)
    engine._journal_write("0xabc", "T", "D_MIGRATED", ev, cfg=_Cfg())
    rows = list(csv.DictReader(open(journal, encoding="utf-8-sig", errors="ignore")))
    sell = [r for r in rows if r["event_kind"] == "SELL"][-1]
    assert sell["usd"] == "-495.30"


def test_sell_usd_consistent_untouched(journal):
    """usd yang sudah konsisten dgn outcome tidak diubah."""
    engine._journal_init()
    engine._journal_write("0xabc", "T", "C_POSTPUMP",
                          Event(kind="BUY", price=1.0, usd=1000.0, msg="e",
                                regime="C_POSTPUMP"), cfg=_Cfg())
    ev = Event(kind="SELL", price=1.5, usd=500.0, msg="TP",
               regime="C_POSTPUMP", outcome_pct=50.0)
    engine._journal_write("0xabc", "T", "C_POSTPUMP", ev, cfg=_Cfg())
    rows = list(csv.DictReader(open(journal, encoding="utf-8-sig", errors="ignore")))
    sell = [r for r in rows if r["event_kind"] == "SELL"][-1]
    assert sell["usd"] == "500.00"


def test_cfg_none_skips_fix(journal):
    """Caller legacy tanpa cfg (NOTE/discovery) → tidak crash, usd tak diutak-atik."""
    engine._journal_init()
    ev = Event(kind="NOTE", price=0.0, usd=0.0, msg="regime change", regime="DEAD")
    engine._journal_write("0xabc", "T", "DEAD", ev, cfg=None)  # tanpa cfg
    rows = list(csv.DictReader(open(journal, encoding="utf-8-sig", errors="ignore")))
    assert len(rows) == 1
