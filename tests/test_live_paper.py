"""Test Live Paper Runner — semua API di-mock (tanpa network/key).

Verifikasi bahwa runner: seeding history sekali (tidak duplikat journal),
eksekusi paper trade, dan simpan state. Machine pure tetap jalan.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from trenches.config import TrenchesConfig
from trenches.machine import MarketSnapshot

# --- impor live_paper sebagai modul (beri path sys.path) ---
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools import live_paper as lp  # noqa: E402


def _fake_ohlcv_payload(rows):
    """Simulasikan respons OHLCV Gecko: [[ts,o,h,l,c,vol],...] desc."""
    return {"data": {"attributes": {"ohlcv_list": [
        [ts, c, c, c, c, v] for ts, c, v in rows
    ]}}}


@pytest.fixture
def mock_api(monkeypatch, tmp_path):
    """Mock semua HTTP + arahkan state/journal ke tmp_path."""
    monkeypatch.delenv("BIRDEYE_API_KEY", raising=False)
    monkeypatch.delenv("GMGN_API_KEY", raising=False)

    # redirect dirs ke tmp — patch fungsi helper network dirs
    monkeypatch.setattr(lp, "_state_dir", lambda net="solana": tmp_path / "state")
    monkeypatch.setattr(lp, "_journal_csv", lambda net="solana": tmp_path / "live_journal.csv")
    monkeypatch.setattr(lp, "_pools_dir", lambda net="solana": tmp_path / "pools")
    (tmp_path / "state").mkdir(exist_ok=True)
    (tmp_path / "pools").mkdir(exist_ok=True)

    # OHLCV history: pump -> retrace -> absorb -> reclaim (healthy)
    hist = [
        (1700000000, 1.00, 8000), (1700000300, 1.10, 9000),
        (1700000600, 1.40, 30000), (1700000900, 1.90, 35000), (1700001200, 2.10, 40000),
        (1700001500, 1.85, 25000), (1700001800, 1.60, 18000), (1700002100, 1.42, 12000),
        (1700002400, 1.36, 9000),
        (1700002700, 1.38, 5000), (1700003000, 1.37, 4800), (1700003300, 1.39, 4500),
        (1700003600, 1.38, 4200), (1700003900, 1.40, 4000), (1700004200, 1.41, 3800),
        (1700004500, 1.39, 3600), (1700004800, 1.40, 3400),
        (1700005100, 1.60, 10000), (1700005400, 1.62, 10500), (1700005700, 1.64, 11000),
    ]
    payload = _fake_ohlcv_payload(hist)

    calls = {"pool_ohlcv": 0, "pool_snap": 0, "trending": 0}

    def fake_http_json(url, timeout=20, headers=None):
        calls["trending"] += 1
        return {"data": [{"id": "solana_TESTPOOL"}]}

    monkeypatch.setattr(lp, "_http_json", fake_http_json)

    def fake_pool_snapshot(cfg, pool, network="solana"):
        calls["pool_snap"] += 1
        return MarketSnapshot(ts=1700005700 + 300, price_usd=1.64,
                              volume_usd=11000, liquidity_usd=50000)

    monkeypatch.setattr(lp, "gecko_pool_snapshot", fake_pool_snapshot)

    # fetch OHLCV: pertama buat cache (panggil _http_json utk ohlcv? pakai payload lgsg)
    def fake_fetch(cfg, pool):
        # tulis CSV sekali, lalu load
        csv_path = tmp_path / "pools" / f"{pool}.csv"
        if not csv_path.exists():
            import csv
            with open(csv_path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["ts", "open", "high", "low", "close", "volume_usd"])
                for row in hist:
                    w.writerow([row[0], row[1], row[1], row[1], row[1], row[2]])
        return lp.load_ohlcv_csv(csv_path)

    monkeypatch.setattr(lp, "_fetch_ohlcv", fake_fetch)
    # kurangi sleep biar cepat
    monkeypatch.setattr(lp, "SLEEP_S", 0.0)
    monkeypatch.setattr(lp, "_sleep", lambda: None)

    return calls


def test_live_paper_seeds_history_once(mock_api, tmp_path):
    """Seeding history terjadi sekali -> journal tidak duplikat.

    Seeding = warm-up machine SAJA (tidak menulis trade backtest ke journal).
    Journal hanya berisi event dari snapshot LIVE (maks 1 BUY dari mock),
    bukan rangkaian trade TP/SL dari replay history.
    """
    cfg = TrenchesConfig.from_settings(capital_usd=1000)
    runner = lp.LivePaperRunner(cfg, interval_s=1, max_pools=1)
    runner._process_pool("TESTPOOL")
    lines1 = tmp_path.joinpath("live_journal.csv").read_text(encoding="utf-8").strip().splitlines()
    # Tidak ada SELL_TP/SELL_SL dari replay history (hanya header + maks 1 BUY live)
    assert all("SELL" not in ln for ln in lines1[1:])
    assert lines1[0].startswith("ts,")
    # process lagi (cycle 2) — tetap tidak bertambah (state tersimpan)
    runner._process_pool("TESTPOOL")
    lines2 = tmp_path.joinpath("live_journal.csv").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines1) == len(lines2)


def test_live_paper_writes_state(mock_api, tmp_path):
    cfg = TrenchesConfig.from_settings(capital_usd=1000)
    runner = lp.LivePaperRunner(cfg, interval_s=1, max_pools=1)
    runner._process_pool("TESTPOOL")
    state_files = list((tmp_path / "state").glob("*.json"))
    assert len(state_files) >= 1
