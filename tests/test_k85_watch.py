# -*- coding: utf-8 -*-
"""K85 tests — real-time SL watch (intra-bar crash protection)."""
import pytest
import sys, os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.base import Event
from regime.config import RegimeConfig


class _Pos:
    def __init__(self, price=0.001, sl_px=0.00065):
        self.price = price
        self.sl_px = sl_px


class _Strat:
    def __init__(self, price=0.001, sl_px=0.00065):
        self.pos = _Pos(price, sl_px)
        self.regime = "C_POSTPUMP"


class TestK85:
    def test_config_has_interval(self):
        """K85c (13/10): 180 s → 90 s (drift fill-vs-level jalur K85 terukur negatif)."""
        c = RegimeConfig()
        assert c.k85_watch_interval_s == 90.0

    def test_interval_knob_dipakai_loop(self, monkeypatch, capsys):
        """Interval dari cfg benar-benar dipakai loop (bukan angka mati di engine)."""
        import threading
        engine._K85_OPEN.clear()
        c = RegimeConfig(k85_watch_interval_s=45.0)
        stop = threading.Event()
        stop.set()
        engine._k85_watch_loop(c, stop_event=stop)
        assert "(interval 45s)" in capsys.readouterr().out

    def test_fetch_price_invalid_addr(self):
        """Address tidak valid (bukan 42 char) → None tanpa API call."""
        assert engine._k85_fetch_price("0xshort") is None

    def test_watch_loop_sl_triggered(self, monkeypatch, tmp_path):
        """Live px menembus SL → SELL event dijurnal, pos di-clear."""
        monkeypatch.setattr(engine, "_k85_fetch_price", lambda tf: 0.0005)  # < SL 0.00065
        monkeypatch.setattr(engine, "_tg_send", lambda msg: None)
        # fake journal di tmp:
        journal = tmp_path / "journal.csv"
        journal.write_text("\ufeffts,token,symbol,regime,event_kind,price,usd,outcome_pct,msg,holders_delta,lower_high_count,absorb_bars,retrace_pct,vol_ratio,mcap_usd\n",
                           encoding="utf-8")
        monkeypatch.setattr(engine, "JOURNAL", tmp_path / "journal.csv")
        strat = _Strat()
        engine._K85_OPEN.clear()
        engine._K85_OPEN["0xabc"] = {"st": object(), "strat": strat,
                                     "meta": {"symbol": "TEST"}, "token_full": "0x" + "a" * 40}
        # jalankan 1 iterasi (stop setelah 1 pass):
        import threading
        stop = threading.Event()
        stop.set()
        engine._k85_watch_loop(RegimeConfig(), stop_event=stop)
        assert "0xabc" not in engine._K85_OPEN
        assert strat.pos is None
        content = journal.read_text(encoding="utf-8")
        assert "K85 real-time SL" in content

    def test_watch_loop_no_sl_pass(self, monkeypatch, tmp_path):
        """Harga di atas SL → tidak ada exit."""
        monkeypatch.setattr(engine, "_k85_fetch_price", lambda tf: 0.0009)  # > SL
        journal = tmp_path / "journal.csv"
        journal.write_text("\ufeffts,token,symbol,regime,event_kind,price,usd,outcome_pct,msg,holders_delta,lower_high_count,absorb_bars,retrace_pct,vol_ratio,mcap_usd\n",
                           encoding="utf-8")
        monkeypatch.setattr(engine, "JOURNAL", tmp_path / "journal.csv")
        strat = _Strat()
        engine._K85_OPEN.clear()
        engine._K85_OPEN["0xabc"] = {"st": object(), "strat": strat,
                                     "meta": {"symbol": "TEST"}, "token_full": "0x" + "a" * 40}
        import threading
        stop = threading.Event()
        stop.set()
        engine._k85_watch_loop(RegimeConfig(), stop_event=stop)
        assert strat.pos is not None  # posisi tetap
        assert "0xabc" in engine._K85_OPEN

    def test_register_on_buy_journal(self, monkeypatch, tmp_path):
        """BUY dijurnal → ter-registrasi di _K85_OPEN; SELL → deregistrasi."""
        # (registrasi dilakukan di main loop setelah _journal_write —
        #  test unit ini memverifikasi logika pop pada SELL via watch loop)
        strat = _Strat()
        engine._K85_OPEN.clear()
        engine._K85_OPEN["0xtok"] = {"st": object(), "strat": strat,
                                     "meta": {"symbol": "X"}, "token_full": "0x" + "a" * 40}
        strat.pos = None  # posisi sudah ditutup oleh bar-based exit
        import threading
        stop = threading.Event()
        stop.set()
        monkeypatch.setattr(engine, "JOURNAL", tmp_path / "j.csv")
        engine._k85_watch_loop(RegimeConfig(), stop_event=stop)
        assert "0xtok" not in engine._K85_OPEN  # cleanup posisi mati

    def test_watch_loop_trailing_triggered(self, monkeypatch, tmp_path):
        """K85b: live px < peak*(1-trail) → SELL trailing real-time."""
        monkeypatch.setattr(engine, "_k85_fetch_price", lambda tf: 0.0005)
        monkeypatch.setattr(engine, "_tg_send", lambda msg: None)
        journal = tmp_path / "journal.csv"
        journal.write_text(
            "\ufeffts,token,symbol,regime,event_kind,price,usd,outcome_pct,msg,holders_delta,lower_high_count,absorb_bars,retrace_pct,vol_ratio,mcap_usd\n",
            encoding="utf-8")
        monkeypatch.setattr(engine, "JOURNAL", tmp_path / "journal.csv")
        strat = _Strat()
        strat.pos.sl_px = 0.0001  # SL jauh di bawah live → tidak trigger
        strat.pos.trail_pct = 0.15
        strat.pos.trail_peak = 0.001  # peak tinggi; live 0.0005 < 0.00085
        engine._K85_OPEN.clear()
        engine._K85_OPEN["0xabc"] = {"st": object(), "strat": strat,
                                     "meta": {"symbol": "TEST"}, "token_full": "0x" + "a" * 40}
        import threading
        stop = threading.Event()
        stop.set()
        engine._k85_watch_loop(RegimeConfig(), stop_event=stop)
        assert strat.pos is None
        content = journal.read_text(encoding="utf-8")
        assert "trailing" in content

    def test_watch_loop_trailing_updated(self, monkeypatch, tmp_path):
        """Live px di atas trail trigger → trail_peak ikut naik (track live peak)."""
        monkeypatch.setattr(engine, "_k85_fetch_price", lambda tf: 0.0012)
        monkeypatch.setattr(engine, "_tg_send", lambda msg: None)
        journal = tmp_path / "journal.csv"
        journal.write_text(
            "\ufeffts,token,symbol,regime,event_kind,price,usd,outcome_pct,msg,holders_delta,lower_high_count,absorb_bars,retrace_pct,vol_ratio,mcap_usd\n",
            encoding="utf-8")
        monkeypatch.setattr(engine, "JOURNAL", tmp_path / "journal.csv")
        strat = _Strat()
        strat.pos.trail_pct = 0.15
        strat.pos.trail_peak = 0.001
        engine._K85_OPEN.clear()
        engine._K85_OPEN["0xabc"] = {"st": object(), "strat": strat,
                                     "meta": {"symbol": "TEST"}, "token_full": "0x" + "a" * 40}
        import threading
        stop = threading.Event()
        stop.set()
        engine._k85_watch_loop(RegimeConfig(), stop_event=stop)
        assert strat.pos is not None
        assert strat.pos.trail_peak == 0.0012  # peak live ter-update
