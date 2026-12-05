# -*- coding: utf-8 -*-
"""K26 test — D_MIGRATED entry cap (round >=3 diblok).

Bukti (03/09, n=33 D trades): round 1 avg -1.2%, round 2 -9.9%, round >=3 =
3W/6L USD -1.383 (SL -20% beruntun: 0x508ab5, 0xcbdfea, 0x056b42, 0xf7579d).
A/B counterfactual: cap<=2 saving +$1.383, realized -2.156 -> -773.
Round 2 dipertahankan (win besar: 0xcde4d3 +396, 0x88fbd9 +266).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.base import Event

HEADER = ["ts", "token", "symbol", "regime", "event_kind", "price",
          "usd", "outcome_pct", "msg"]


def _ev(kind="BUY", regime="D_MIGRATED", price=1.0):
    return Event(kind=kind, price=price, regime=regime, msg="t")


def _journal(tmp_path, rows):
    """Buat journal CSV nyata + patch engine.JOURNAL."""
    import csv
    import pathlib
    d = pathlib.Path(tmp_path)
    d.mkdir(parents=True, exist_ok=True)
    p = d / "regime_journal.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        for r in rows:
            w.writerow(r)
    return p


def test_cap_blocks_third_d_entry(tmp_path, monkeypatch):
    """2x BUY D sebelumnya -> BUY D ke-3 diblok."""
    rows = [
        ["1", "tok", "X", "D_MIGRATED", "BUY", "1.0", "1000", "", "e"],
        ["2", "tok", "X", "D_MIGRATED", "SELL", "0.9", "-100", "-10", "SL"],
        ["3", "tok", "X", "D_MIGRATED", "BUY", "1.0", "1000", "", "e"],
        ["4", "tok", "X", "D_MIGRATED", "SELL", "0.9", "-100", "-10", "SL"],
    ]
    monkeypatch.setattr(engine, "JOURNAL", _journal(tmp_path, rows))
    out = engine._apply_d_entry_cap_gate(_ev(), "tok")
    assert out.kind == "NOTE", out
    assert "cap" in out.msg


def test_cap_allows_first_and_second(tmp_path, monkeypatch):
    rows1 = [["1", "tok", "X", "D_MIGRATED", "BUY", "1.0", "1000", "", "e"]]
    monkeypatch.setattr(engine, "JOURNAL", _journal(tmp_path / "1", rows1))
    out = engine._apply_d_entry_cap_gate(_ev(), "tok")
    assert out.kind == "BUY", out  # 1 entry sebelumnya -> entry ke-2 boleh

    rows2 = rows1 + [
        ["2", "tok", "X", "D_MIGRATED", "SELL", "1.1", "100", "10", "TP"],
        ["3", "tok", "X", "D_MIGRATED", "BUY", "1.0", "1000", "", "e"],
    ]
    monkeypatch.setattr(engine, "JOURNAL", _journal(tmp_path / "2", rows2))
    out = engine._apply_d_entry_cap_gate(_ev(), "tok")
    assert out.kind == "NOTE", out  # 2 entry sebelumnya -> entry ke-3 DIBLOK


def test_cap_only_d_regime(tmp_path, monkeypatch):
    """C_POSTPUMP & B_MOMENTUM tidak tersentuh."""
    rows = [["1", "tok", "X", "D_MIGRATED", "BUY", "1.0", "1000", "", "e"]] * 5
    monkeypatch.setattr(engine, "JOURNAL", _journal(tmp_path, rows))
    for reg in ("C_POSTPUMP", "B_MOMENTUM"):
        out = engine._apply_d_entry_cap_gate(_ev("BUY", reg), "tok")
        assert out.kind == "BUY", out


def test_cap_sell_untouched(tmp_path, monkeypatch):
    rows = [["1", "tok", "X", "D_MIGRATED", "BUY", "1.0", "1000", "", "e"]] * 5
    monkeypatch.setattr(engine, "JOURNAL", _journal(tmp_path, rows))
    out = engine._apply_d_entry_cap_gate(_ev("SELL"), "tok")
    assert out.kind == "SELL", out


def test_count_d_entries_counts_only_d_buys(tmp_path, monkeypatch):
    rows = [
        ["1", "tok", "X", "D_MIGRATED", "BUY", "1.0", "1000", "", "e"],
        ["2", "tok", "X", "C_POSTPUMP", "BUY", "1.0", "1000", "", "e"],
        ["3", "tok", "X", "D_MIGRATED", "BUY", "1.0", "1000", "", "e"],
        ["4", "tok", "X", "D_MIGRATED", "SELL", "0.9", "-100", "-10", "SL"],
    ]
    monkeypatch.setattr(engine, "JOURNAL", _journal(tmp_path, rows))
    assert engine._count_d_entries("tok") == 2


def test_count_d_entries_missing_journal(tmp_path, monkeypatch):
    """JOURNAL tidak ada -> 0 (jangan crash, jangan blok)."""
    import pathlib
    monkeypatch.setattr(engine, "JOURNAL",
                        pathlib.Path(tmp_path) / "no_such.csv")
    assert engine._count_d_entries("tok") == 0
    out = engine._apply_d_entry_cap_gate(_ev(), "tok")
    assert out.kind == "BUY", out
