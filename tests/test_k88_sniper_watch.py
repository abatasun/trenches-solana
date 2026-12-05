# -*- coding: utf-8 -*-
"""K88 tests — sniper real-time SL watch."""
import pytest, json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import k88_sniper_watch as k88mod
from k88_sniper_watch import K88Watch, SNIPER_SL_PCT, SNIPER_TRAIL_PCT


def _pos(sym, entry, qty=1000.0, addr=None):
    return {"wallet": "W", "token": addr or ("0x" + "a" * 40), "symbol": sym,
            "entry_price": entry, "ts": 0, "qty": qty}


@pytest.fixture()
def watch(tmp_path):
    st_path = tmp_path / "sniper_state.json"
    jr_path = tmp_path / "sniper_journal.csv"
    st = {"positions": {}, "closed_positions": [], "seen_tx": [], "alerted_tokens": [], "bursts": [], "burst_fired": []}
    st_path.write_text(json.dumps(st), encoding="utf-8")
    w = K88Watch(str(st_path), str(jr_path))
    # stub harga fetch:
    return w, st_path, jr_path


class TestK88Sniper:
    def test_constants(self):
        assert SNIPER_SL_PCT == -35.0
        assert SNIPER_TRAIL_PCT == 20.0

    def test_sl_cut(self, watch, monkeypatch):
        w, st_path, jr_path = watch
        st = json.load(open(st_path, encoding="utf-8"))
        st["positions"]["t1"] = _pos("CAP", 0.001)  # entry 0.001
        st_path.write_text(json.dumps(st), encoding="utf-8")
        monkeypatch.setattr(k88mod, "_fetch_price_dexscreener", lambda a: 0.0005)  # -50%
        cuts = w.check_once()
        assert len(cuts) == 1 and cuts[0]["outcome"] == pytest.approx(-50.0, abs=1)
        st = json.load(open(st_path, encoding="utf-8"))
        assert len(st["positions"]) == 0 and len(st["closed_positions"]) == 1
        assert "K88" in st["closed_positions"][0]["exit_reason"]

    def test_trail_cut(self, watch, monkeypatch):
        w, st_path, jr_path = watch
        st = json.load(open(st_path, encoding="utf-8"))
        st["positions"]["t2"] = _pos("WIN", 0.001)  # entry 0.001
        st_path.write_text(json.dumps(st), encoding="utf-8")
        w.peak_track["0x" + "a" * 40] = 0.002   # peak +100%
        monkeypatch.setattr(k88mod, "_fetch_price_dexscreener", lambda a: 0.0015)  # -25% dari peak
        cuts = w.check_once()
        assert len(cuts) == 1 and "trailing" in cuts[0]["reason"]

    def test_healthy_position_passes(self, watch, monkeypatch):
        w, st_path, jr_path = watch
        st = json.load(open(st_path, encoding="utf-8"))
        st["positions"]["t3"] = _pos("OK", 0.001)
        st_path.write_text(json.dumps(st), encoding="utf-8")
        monkeypatch.setattr(k88mod, "_fetch_price_dexscreener", lambda a: 0.0011)  # +10%
        cuts = w.check_once()
        assert len(cuts) == 0
        st = json.load(open(st_path, encoding="utf-8"))
        assert len(st["positions"]) == 1

    def test_no_positions_noop(self, watch):
        w, _, _ = watch
        cuts = w.check_once()
        assert cuts == []

    def test_price_unavailable_skips(self, watch, monkeypatch):
        w, st_path, jr_path = watch
        st = json.load(open(st_path, encoding="utf-8"))
        st["positions"]["t4"] = _pos("GONE", 0.001)
        st_path.write_text(json.dumps(st), encoding="utf-8")
        monkeypatch.setattr(k88mod, "_fetch_price_dexscreener", lambda a: None)
        cuts = w.check_once()
        assert cuts == []
        st = json.load(open(st_path, encoding="utf-8"))
        assert len(st["positions"]) == 1  # tidak dibuang

    def test_journal_written(self, watch, monkeypatch):
        w, st_path, jr_path = watch
        st = json.load(open(st_path, encoding="utf-8"))
        st["positions"]["t5"] = _pos("CAP2", 0.001)
        st_path.write_text(json.dumps(st), encoding="utf-8")
        monkeypatch.setattr(k88mod, "_fetch_price_dexscreener", lambda a: 0.0004)
        w.check_once()
        content = jr_path.read_text(encoding="utf-8")
        assert "SELL" in content and "CAP2" in content
