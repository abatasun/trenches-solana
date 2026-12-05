# -*- coding: utf-8 -*-
"""Test bs_entry_report.py — join bs_entry shadow ke outcome jurnal (read-only)."""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import bs_entry_report as rep


def _write_journal(path, rows):
    cols = ["ts", "token", "symbol", "regime", "event_kind", "price", "usd",
            "outcome_pct", "msg"]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def test_join_outcome_first_sell_after_entry(tmp_path, monkeypatch):
    journal = tmp_path / "regime_journal.csv"
    _write_journal(journal, [
        dict(ts="100", token="0xabc" + "0" * 36, symbol="T", regime="B_MOMENTUM",
             event_kind="BUY", price="0.001", usd="500", outcome_pct="", msg=""),
        dict(ts="200", token="0xabc" + "0" * 36, symbol="T", regime="B_MOMENTUM",
             event_kind="SELL", price="0.0009", usd="-500", outcome_pct="-10.0", msg=""),
        dict(ts="300", token="0xabc" + "0" * 36, symbol="T", regime="B_MOMENTUM",
             event_kind="SELL", price="0.0012", usd="-500", outcome_pct="+20.0", msg=""),
    ])
    monkeypatch.setattr(rep, "JOURNAL", journal)
    per_token, prefixes = rep._load_journal()
    full = "0xabc" + "0" * 36
    # SELL pertama setelah entry_ts=150 → -10.0 (bukan SELL kedua)
    out, _ = rep._outcome_for(full, 150, per_token)
    assert out == -10.0
    # sebelum BUY → tanpa SELL → None (open)
    out2, _ = rep._outcome_for(full, 50, per_token)
    assert out2 is None


def test_resolve_prefix_unique_and_ambiguous(tmp_path, monkeypatch):
    journal = tmp_path / "regime_journal.csv"
    tok1 = "0xaaa" + "0" * 36
    tok2 = "0xbbb" + "0" * 36
    _write_journal(journal, [
        dict(ts="1", token=tok1, symbol="A", regime="B", event_kind="BUY",
             price="1", usd="1", outcome_pct="", msg=""),
        dict(ts="2", token=tok2, symbol="B", regime="B", event_kind="BUY",
             price="1", usd="1", outcome_pct="", msg=""),
    ])
    monkeypatch.setattr(rep, "JOURNAL", journal)
    per_token, prefixes = rep._load_journal()
    assert rep._resolve(tok1[:16], per_token, prefixes) == tok1
    # prefix tumpang-tindih → None (jangan menebak)
    tok3 = "0xaac" + "0" * 36
    assert rep._resolve(tok3[:16], per_token, prefixes) is None


def test_bucket_boundaries():
    assert rep.bucket(None) == "NO-BS"
    assert rep.bucket(0.9).startswith("a")
    assert rep.bucket(1.5).startswith("b")
    assert rep.bucket(2.0).startswith("c")
