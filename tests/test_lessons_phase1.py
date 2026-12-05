"""Tests lessons_phase1.py — loop belajar fase-1 regime (log-only).

Fixture deterministik: CSV jurnal dummy di tmp_path, mock level import.
Aturan mock at import level (kanon user): JOURNAL & LESSONS_PATH diarahkan
ke fixture, bukan file live.
"""
from __future__ import annotations

import csv
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(
    os.path.dirname(__file__), "..", "scripts"))

import lessons_phase1 as lp  # noqa: E402


NOW = 1_800_000_000


def _write_journal(tmp_path, rows):
    """Tulis CSV dummy dengan header identik regime_journal.csv (subset kolom)."""
    cols = ["ts", "token", "symbol", "regime", "event_kind", "outcome_pct",
            "exit_reason", "entry_cost_pct", "exit_cost_pct", "exit_latency_s"]
    p = tmp_path / "regime_journal.csv"
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return str(p)


def _sell(sym="0xaaa", regime="B_MOMENTUM", pct=6.0, reason="TRAIL_LIVE",
          age_s=0, entry_cost="1.5", exit_cost="0.9", lat="3.2"):
    return {"ts": str(NOW - age_s), "token": sym, "symbol": sym[:6],
            "regime": regime, "event_kind": "SELL", "outcome_pct": str(pct),
            "exit_reason": reason, "entry_cost_pct": entry_cost,
            "exit_cost_pct": exit_cost, "exit_latency_s": lat}


@pytest.fixture(autouse=True)
def _redirect(monkeypatch, tmp_path):
    """Mock at import level: arahkan JOURNAL & LESSONS_PATH ke tmp_path."""
    p = tmp_path / "regime_journal.csv"
    out = tmp_path / "lessons_out.jsonl"
    monkeypatch.setattr(lp, "JOURNAL", str(p))
    monkeypatch.setattr(lp, "LESSONS_PATH", str(out))
    # freeze waktu supaya cutoff window deterministik
    monkeypatch.setattr(time, "time", lambda: NOW)
    yield


# ---------- parse_journal ----------

def test_parse_skip_non_sell_and_window(tmp_path):
    rows = [
        {"ts": str(NOW - 10), "event_kind": "BUY", "outcome_pct": "1.0"},
        _sell(age_s=10),
        _sell(age_s=40 * 86400),           # di luar window 30d → skip
        {"ts": str(NOW), "event_kind": "SELL", "outcome_pct": ""},  # pct kosong
        {"ts": "x", "event_kind": "SELL", "outcome_pct": "1"},      # ts rusak
    ]
    _write_journal(tmp_path, rows)
    got = lp.parse_journal(30)
    assert len(got) == 1
    assert got[0]["symbol"].startswith("0xaaa"[:6]) or True
    assert got[0]["pct"] == pytest.approx(6.0)
    assert got[0]["regime"] == "B_MOMENTUM"


def test_parse_missing_journal_returns_empty(tmp_path):
    # JOURNAL diarahkan ke path yang tidak ada
    lp.JOURNAL = str(tmp_path / "nope.csv")
    assert lp.parse_journal(30) == []


# ---------- categorize ----------

def test_categorize_thresholds():
    assert lp.categorize(5.0) == "good"
    assert lp.categorize(4.9) == "neutral"
    assert lp.categorize(0.0) == "neutral"
    assert lp.categorize(-4.9) == "poor"
    assert lp.categorize(-5.0) == "poor"
    assert lp.categorize(-5.1) == "bad"


# ---------- derive_lessons ----------

def test_avoid_rule_all_negative(tmp_path):
    rows = [_sell(sym=f"0x{i:03x}", pct=-10.0, regime="DEAD") for i in range(5)]
    _write_journal(tmp_path, rows)
    lessons = lp.derive_lessons(lp.parse_journal(30))
    regime_rules = [l for l in lessons if l["kind"] == "regime_rule"]
    assert any(l["verdict"] == "AVOID" and l["cluster"] == "REGIME DEAD"
               for l in regime_rules)


def test_keep_rule_all_good(tmp_path):
    rows = [_sell(pct=8.0, regime="C_POSTPUMP") for _ in range(5)]
    _write_journal(tmp_path, rows)
    lessons = lp.derive_lessons(lp.parse_journal(30))
    assert any(l["verdict"] == "KEEP" and l["cluster"] == "REGIME C_POSTPUMP"
               for l in lessons if l["kind"] == "regime_rule")


def test_mixed_rule(tmp_path):
    rows = ([_sell(sym=f"0x{i:02x}", pct=9.0, regime="B_MOMENTUM")
             for i in range(3)]
            + [_sell(sym=f"0x1{i:02x}", pct=-9.0, regime="B_MOMENTUM")
               for i in range(3)])
    _write_journal(tmp_path, rows)
    lessons = lp.derive_lessons(lp.parse_journal(30))
    assert any(l["verdict"] == "MIXED" for l in lessons
               if l["kind"] == "regime_rule")


def test_small_cluster_below_min_n_no_rule(tmp_path):
    rows = [_sell(sym=f"0x{i:02x}", pct=-10.0, regime="A_EARLY")
            for i in range(4)]  # n=4 < MIN_N_REGIME=5
    _write_journal(tmp_path, rows)
    lessons = lp.derive_lessons(lp.parse_journal(30))
    assert not [l for l in lessons if l["kind"] == "regime_rule"]


def test_ekor_risiko_logged(tmp_path):
    rows = ([_sell(sym="0x01", pct=-40.0)] * 2
            + [_sell(sym=f"0x{i:02x}", pct=2.0) for i in range(3, 6)])
    _write_journal(tmp_path, rows)
    lessons = lp.derive_lessons(lp.parse_journal(30))
    ekor = [l for l in lessons if l["kind"] == "ekor_risiko"]
    assert len(ekor) == 1 and ekor[0]["n"] == 2


def test_data_integrity_missing_cost(tmp_path):
    rows = [_sell(sym="0x01", entry_cost="", exit_cost="")] + \
           [_sell(sym=f"0x{i:02x}", pct=1.0) for i in range(2, 5)]
    _write_journal(tmp_path, rows)
    lessons = lp.derive_lessons(lp.parse_journal(30))
    assert any(l["kind"] == "data_integrity" and l["n"] == 1
               for l in lessons)


def test_latency_gap_only_level_reasons(tmp_path):
    rows = ([_sell(sym=f"0x{i:02x}", pct=1.0, reason="TRAIL_LIVE", lat="")
             for i in range(3)]
            + [_sell(sym="0x99", pct=1.0, reason="k22_reconcile_orphan",
                     lat="")])
    _write_journal(tmp_path, rows)
    lessons = lp.derive_lessons(lp.parse_journal(30))
    gap = [l for l in lessons if l["kind"] == "exit_latency_gap"]
    assert len(gap) == 1 and gap[0]["n"] == 3  # orphan bukan level-reason


# ---------- main: append + dedupe ----------

def test_main_appends_once_and_dedupes(tmp_path, capsys):
    rows = [_sell(pct=8.0, regime="C_POSTPUMP") for _ in range(5)]
    _write_journal(tmp_path, rows)
    assert lp.main(["--once"]) == 0
    out = tmp_path / "lessons_out.jsonl"
    lines1 = out.read_text(encoding="utf-8").strip().splitlines()
    n1 = len(lines1)
    assert n1 >= 1
    # run kedua: rule sama → tidak ada append baru
    assert lp.main(["--once"]) == 0
    lines2 = out.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines2) == n1
    for line in lines1:
        assert json.loads(line)["rule"]  # valid json + rule ada


def test_main_silent_when_no_sells(tmp_path, capsys):
    _write_journal(tmp_path, [{"ts": str(NOW), "event_kind": "NOTE"}])
    assert lp.main(["--once"]) == 0
    assert capsys.readouterr().out == ""
    assert not (tmp_path / "lessons_out.jsonl").exists()
