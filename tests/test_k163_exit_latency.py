# -*- coding: utf-8 -*-
"""K163 (11/11): kolom jurnal exit-latency (exit_trigger_ts/exit_confirm_ts/exit_latency_s).

Kontrak:
1. Migrasi header ADITIF di ujung — kolom lama tidak bergeser, baris lama di-pad kosong.
2. TP_LIVE/TRAIL_LIVE (jalur _live_sl_exit): trigger ts = kondisi pertama terpenuhi,
   confirm ts = SELL; latency = confirm - trigger.
3. Jalur K85 intra-bar (TP level / NOMFE / trailing intra-bar): latency "0"
   (dieksekusi langsung saat kondisi terpenuhi).
4. SL/NOMFE/bar-exit tanpa trigger ts → kolom kosong (jujur kosong).
5. Fail-open: TokenState stub (setattr gagal) tidak boleh bikin exit gagal.
"""
import csv
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from regime import engine as eng  # noqa: E402
from regime.base import Event  # noqa: E402


def _mk_journal(tmp_path):
    p = tmp_path / "journal.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ts", "token", "symbol", "regime", "event_kind", "price", "usd",
                    "outcome_pct", "msg", "holders_delta", "lower_high_count",
                    "absorb_bars", "retrace_pct", "vol_ratio", "mcap_usd",
                    "entry_cost_pct", "exit_cost_pct", "bars_to_mfe", "mfe_pct",
                    "executor_regime", "holders_at_exit", "liq_ratio_exit",
                    "vol_ratio_exit", "px_onchain", "dev_onchain_pct", "dev_usd_pct",
                    "onchain_kind", "onchain_block", "onchain_hash", "onchain_verdict",
                    "onchain_pool", "entry_ctx_json", "exit_reason", "entry_usd"])
        w.writerow(["1", "0xabc", "SYM", "B_MOMENTUM", "BUY", "1", "100", "", "x",
                    "", "", "", "", "", "", "", "", "", "", "", "", "", "",
                    "", "", "", "", "", "", "", "", "", "", "100"])
    return p


def test_k163_migrasi_header_aditif(tmp_path, monkeypatch):
    """Header lama 34 kolom → +3 kolom K163 di ujung, baris lama di-pad kosong."""
    jp = _mk_journal(tmp_path)
    monkeypatch.setattr(eng, "JOURNAL", jp)
    eng._JOURNAL_NCOL.clear()
    assert eng._journal_append_columns(list(eng.EXIT_LATENCY_COLS)) is True
    rows = list(csv.reader(open(jp, encoding="utf-8")))
    assert rows[0][-3:] == ["exit_trigger_ts", "exit_confirm_ts", "exit_latency_s"]
    assert len(rows[0]) == 37
    assert rows[0][33] == "entry_usd"                      # kolom lama tidak bergeser
    assert len(rows[1]) == 37 and rows[1][33] == "100"      # data lama utuh
    assert rows[1][-3:] == ["", "", ""]                     # pad kosong


def test_k163_live_tp_latency_dihitung(tmp_path, monkeypatch):
    """TP_LIVE 2-cycle: trigger ts disimpan di kondisi pertama, latency = confirm - trigger."""
    jp = _mk_journal(tmp_path)
    monkeypatch.setattr(eng, "JOURNAL", jp)
    eng._JOURNAL_NCOL.clear()
    eng._OPEN_BY_TOKEN = {"0xabc": 1}

    class Cfg:
        capital_usd = 100.0

    class Pos:
        price = 1.0
        entry_usd = 100.0

    ev = Event(kind="SELL", price=1.5, usd=0.0, regime="B_MOMENTUM",
               outcome_pct=50.0, msg="TP live-check")
    ev.ctx = {"exit_mode": "live", "exit_trigger_ts": "1794320000",
              "exit_confirm_ts": "1794323600", "exit_latency_s": "3600"}
    eng._journal_write("0xabc", "SYM", "B_MOMENTUM", ev, ctx={}, cfg=Cfg(), pos=Pos())
    rows = list(csv.DictReader(open(jp, encoding="utf-8-sig")))
    sell = [r for r in rows if r["event_kind"] == "SELL"][-1]
    assert sell["exit_trigger_ts"] == "1794320000"
    assert sell["exit_confirm_ts"] == "1794323600"
    assert sell["exit_latency_s"] == "3600"


def test_k163_bar_exit_kolom_kosong(tmp_path, monkeypatch):
    """Bar-exit tanpa ctx latency → kolom kosong (jujur), bukan diisi nilai palsu."""
    jp = _mk_journal(tmp_path)
    monkeypatch.setattr(eng, "JOURNAL", jp)
    eng._JOURNAL_NCOL.clear()
    eng._OPEN_BY_TOKEN = {"0xabc": 1}

    class Cfg:
        capital_usd = 100.0

    class Pos:
        price = 1.0
        entry_usd = 100.0

    ev = Event(kind="SELL", price=0.9, usd=0.0, regime="B_MOMENTUM",
               outcome_pct=-10.0, msg="trailing bar")
    eng._journal_write("0xabc", "SYM", "B_MOMENTUM", ev, ctx={}, cfg=Cfg(), pos=Pos())
    rows = list(csv.DictReader(open(jp, encoding="utf-8-sig")))
    sell = [r for r in rows if r["event_kind"] == "SELL"][-1]
    assert sell["exit_trigger_ts"] == ""
    assert sell["exit_confirm_ts"] == ""
    assert sell["exit_latency_s"] == ""


def test_k163_k85_latency_nol(tmp_path, monkeypatch):
    """Jalur K85 intra-bar: trigger=confirm=fill → latency_s '0'."""
    jp = _mk_journal(tmp_path)
    monkeypatch.setattr(eng, "JOURNAL", jp)
    eng._JOURNAL_NCOL.clear()
    eng._OPEN_BY_TOKEN = {"0xabc": 1}

    class Cfg:
        capital_usd = 100.0

    class Pos:
        price = 1.0
        entry_usd = 100.0

    ev = Event(kind="SELL", price=1.2, usd=0.0, regime="C_POSTPUMP",
               outcome_pct=20.0, msg="K85 real-time TP: fill di level")
    now = 1794324900
    ev.ctx = {"exit_trigger_ts": f"{now}", "exit_confirm_ts": f"{now}",
              "exit_latency_s": "0"}
    eng._journal_write("0xabc", "SYM", "C_POSTPUMP", ev, ctx={}, cfg=Cfg(), pos=Pos())
    rows = list(csv.DictReader(open(jp, encoding="utf-8-sig")))
    sell = [r for r in rows if r["event_kind"] == "SELL"][-1]
    assert sell["exit_latency_s"] == "0"
    assert sell["exit_trigger_ts"] == sell["exit_confirm_ts"]
