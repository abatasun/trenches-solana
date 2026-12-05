# -*- coding: utf-8 -*-
"""Fix 04/10 — exit K85 membersihkan state file + `save_token_state` atomik.

BUG (nyata, CRADLE 0x285a9d): exit intra-bar (SL/trailing real-time) hanya
set `strat.pos = None` di memori; file `logs/regime_state/<token>.json` baru
ditulis ulang di cycle 60 menit BERIKUTNYA, dan hanya kalau token itu masih
ikut discan. Token yang keluar watchlist → `strategy_pos` nyangkut
(SELL 15:50, file tetap bilang open @ 14:53) → viewer Telegram
(@Uusregime_bot /posisi, /status, alert near-SL) menampilkan posisi hantu.

Test ini membuktikan: setelah 1 pass watch loop, FILE DI DISK sudah bersih
(tanpa perlu cycle berikutnya), dan tulisannya atomik (tidak ada .tmp sisa,
tidak ada JSON robek).
"""
import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine, state
from regime.config import RegimeConfig
from regime.state import TokenState, load_token_state, save_token_state

TOKEN = "0x" + "a" * 40
JOURNAL_HEADER = (
    "\ufeffts,token,symbol,regime,event_kind,price,usd,outcome_pct,msg,"
    "holders_delta,lower_high_count,absorb_bars,retrace_pct,vol_ratio,mcap_usd\n"
)


class _Pos:
    def __init__(self, price=0.001, sl_px=0.00065):
        self.price = price
        self.sl_px = sl_px


class _Strat:
    def __init__(self, price=0.001, sl_px=0.00065):
        self.pos = _Pos(price, sl_px)
        self.regime = "C_POSTPUMP"


def _state_with_pos():
    st = TokenState(token=TOKEN, symbol="CRADLE", pool_address="0xpool")
    st.strategy_pos = {"price": 0.00122, "ts": 1.0, "sl_px": 0.0007, "bars": 0,
                       "max_bars": 84, "mfe_pct": 0.0, "mfe_bars": 0,
                       "trail_peak": 0.00122}
    return st


def _prep(monkeypatch, tmp_path, live_px):
    """Journal + STATE_DIR di tmp, harga live di-stub, 1 entry K85 terdaftar."""
    journal = tmp_path / "journal.csv"
    journal.write_text(JOURNAL_HEADER, encoding="utf-8")
    monkeypatch.setattr(engine, "JOURNAL", journal)
    monkeypatch.setattr(state, "STATE_DIR", tmp_path)
    monkeypatch.setattr(engine, "_k85_fetch_price", lambda tf: live_px)
    monkeypatch.setattr(engine, "_tg_send", lambda msg: None)
    st = _state_with_pos()
    save_token_state(st)                      # kondisi awal: file bilang OPEN
    assert load_token_state(TOKEN).strategy_pos is not None
    strat = _Strat()
    engine._K85_OPEN.clear()
    engine._K85_OPEN[TOKEN[:14]] = {"st": st, "strat": strat,
                                    "meta": {"symbol": "CRADLE"}, "token_full": TOKEN}
    stop = threading.Event()
    stop.set()                                # 1 pass lalu berhenti
    return st, strat, stop


def _run(cfg=None, stop=None):
    engine._k85_watch_loop(cfg or RegimeConfig(), stop_event=stop)


# --- inti fix: file di disk bersih tanpa menunggu cycle berikutnya ----------

def test_sl_exit_clears_state_file(monkeypatch, tmp_path):
    st, strat, stop = _prep(monkeypatch, tmp_path, live_px=0.0005)  # < SL 0.00065
    _run(stop=stop)
    assert strat.pos is None
    disk = load_token_state(TOKEN)            # dibaca ULANG dari file
    assert disk is not None
    assert disk.strategy_pos is None          # <= inti fix
    assert "K85 real-time SL" in (tmp_path / "journal.csv").read_text(encoding="utf-8")


def test_trailing_exit_clears_state_file(monkeypatch, tmp_path):
    st, strat, stop = _prep(monkeypatch, tmp_path, live_px=0.0005)
    strat.pos.sl_px = 0.0001                  # SL tidak kena
    strat.pos.trail_pct = 0.15
    strat.pos.trail_peak = 0.001              # live 0.0005 < 0.00085 → trailing exit
    _run(stop=stop)
    assert strat.pos is None
    assert load_token_state(TOKEN).strategy_pos is None
    assert "trailing" in (tmp_path / "journal.csv").read_text(encoding="utf-8")


def test_no_sl_keeps_state_open(monkeypatch, tmp_path):
    """Kontrol negatif: harga di atas SL → file TETAP bilang open."""
    st, strat, stop = _prep(monkeypatch, tmp_path, live_px=0.0009)
    _run(stop=stop)
    assert strat.pos is not None
    assert load_token_state(TOKEN).strategy_pos is not None


def test_exit_survives_unsavable_state(monkeypatch, tmp_path):
    """st rusak (tanpa __dict__) → exit tetap jalan, tidak crash watch loop."""
    journal = tmp_path / "journal.csv"
    journal.write_text(JOURNAL_HEADER, encoding="utf-8")
    monkeypatch.setattr(engine, "JOURNAL", journal)
    monkeypatch.setattr(engine, "_k85_fetch_price", lambda tf: 0.0005)
    monkeypatch.setattr(engine, "_tg_send", lambda msg: None)
    strat = _Strat()
    engine._K85_OPEN.clear()
    engine._K85_OPEN[TOKEN[:14]] = {"st": object(), "strat": strat,
                                    "meta": {"symbol": "X"}, "token_full": TOKEN}
    stop = threading.Event()
    stop.set()
    _run(stop=stop)
    assert strat.pos is None                  # exit tetap tercatat
    assert TOKEN[:14] not in engine._K85_OPEN


# --- save_token_state atomik -------------------------------------------------

def test_save_atomic_no_tmp_left(monkeypatch, tmp_path):
    monkeypatch.setattr(state, "STATE_DIR", tmp_path)
    st = _state_with_pos()
    save_token_state(st)
    assert not list(tmp_path.glob("*.tmp"))
    assert load_token_state(TOKEN).strategy_pos["price"] == pytest.approx(0.00122)


def test_save_atomic_overwrite_valid(monkeypatch, tmp_path):
    monkeypatch.setattr(state, "STATE_DIR", tmp_path)
    st = _state_with_pos()
    save_token_state(st)
    st.strategy_pos = None
    save_token_state(st)
    data = (tmp_path / f"{TOKEN}.json").read_text(encoding="utf-8")
    assert '"strategy_pos": null' in data
    assert not list(tmp_path.glob("*.tmp"))


def test_torn_state_file_loads_none(monkeypatch, tmp_path):
    """Dokumentasi mode gagal: file robek → load None (inilah yang dicegah
    tulis atomik); caller harus tahan kondisi ini."""
    monkeypatch.setattr(state, "STATE_DIR", tmp_path)
    (tmp_path / f"{TOKEN}.json").write_text('{"token": "0xaaa', encoding="utf-8")
    assert load_token_state(TOKEN) is None
