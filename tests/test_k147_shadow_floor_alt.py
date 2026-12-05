# -*- coding: utf-8 -*-
"""K147 test (06/11) — SHADOW FLOOR-ALT (log-only, nol gate).

Kandidat yang K122 blokir (mcap<500k) tapi lolos setup alt operator
(mcap>=100k & liq>=50k) dicatat ke jsonl + dilacak 48j (verdict ala radar).
"""
import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import shadow_floor_alt as sfa
from regime import engine
from regime.config import RegimeConfig

_SRC = open(os.path.join(os.path.dirname(__file__), "..", "src",
                         "regime", "engine.py"), encoding="utf-8").read()


class _St:
    def __init__(self, mcap, liq, bars=None, last_px=None):
        self.mcap_usd = mcap
        self.liquidity_usd = liq
        self.bars_4h = bars or []
        self.last_px = last_px


class _Cfg:
    shadow_floor_alt_enabled = True


def _fresh(tmpdir, monkeypatch=None):
    """Arahkan PATH modul ke file sementara + kosongkan TRACK."""
    sfa.PATH = Path(tmpdir) / "shadow_floor_alt.jsonl"
    sfa.TRACK.clear()
    return sfa.PATH


def test_blocked_alt_logged(tmp_path):
    """Kandidat mcap 300k & liq 80k (lolos setup alt) → dicatat."""
    p = _fresh(tmp_path)
    row = sfa.observe_blocked_alt(
        _Cfg(), _St(mcap=300_000.0, liq=80_000.0, last_px=1.2e-4),
        "0xabc1", "TEST", "B_MOMENTUM", 1.4, 8.0,
        msg="SKIP entry: mcap $300,000 < floor $500,000", ev_price=1.2e-4)
    assert row is not None and row["event"] == "BLOCKED_ALT", row
    assert row["mcap_usd"] == 300_000.0 and row["liquidity_usd"] == 80_000.0
    assert p.exists() and len(p.read_text(encoding="utf-8").strip().splitlines()) == 1


def test_above_floor_not_logged(tmp_path):
    """mcap >= 500k bukan kasus floor → jangan catat."""
    _fresh(tmp_path)
    row = sfa.observe_blocked_alt(
        _Cfg(), _St(mcap=700_000.0, liq=80_000.0),
        "0xabc2", "TEST", "B_MOMENTUM", 1.4, 8.0, ev_price=1e-4)
    assert row is None


def test_liq_below_50k_not_logged(tmp_path):
    """liq < 50k → setup alt tidak terpenuhi → jangan catat (bukan kandidat)."""
    _fresh(tmp_path)
    row = sfa.observe_blocked_alt(
        _Cfg(), _St(mcap=300_000.0, liq=20_000.0),
        "0xabc3", "TEST", "B_MOMENTUM", 1.4, 8.0, ev_price=1e-4)
    assert row is None
    row = sfa.observe_blocked_alt(
        _Cfg(), _St(mcap=300_000.0, liq=None),
        "0xabc4", "TEST", "B_MOMENTUM", 1.4, 8.0, ev_price=1e-4)
    assert row is None  # liq tak terukur = bukan kandidat (fail-open log)


def test_mcap_below_100k_not_logged(tmp_path):
    _fresh(tmp_path)
    row = sfa.observe_blocked_alt(
        _Cfg(), _St(mcap=60_000.0, liq=80_000.0),
        "0xabc5", "TEST", "B_MOMENTUM", 1.4, 8.0, ev_price=1e-4)
    assert row is None


def test_flag_off_silent(tmp_path):
    _fresh(tmp_path)
    cfg = _Cfg()
    cfg.shadow_floor_alt_enabled = False
    row = sfa.observe_blocked_alt(
        cfg, _St(mcap=300_000.0, liq=80_000.0),
        "0xabc6", "TEST", "B_MOMENTUM", 1.4, 8.0, ev_price=1e-4)
    assert row is None


def test_verdict_win_dead_flat():
    """Logika vonis ala radar: WIN peak>=+50, DEAD end<=-30, FLAT setelah 48j."""
    tk = {"px": 1.0e-4, "ts": 0.0, "peak_px": 1.6e-4, "peak_ts": 0.0,
          "last_px": 1.2e-4, "mcap": 3e5, "liq": 8e4, "verdict": None}
    assert sfa._verdict(tk, 100.0) == "WIN"       # peak +60%
    tk2 = {"px": 1.0e-4, "ts": 0.0, "peak_px": 1.1e-4, "peak_ts": 0.0,
           "last_px": 6.5e-5, "mcap": 3e5, "liq": 8e4, "verdict": None}
    assert sfa._verdict(tk2, 100.0) == "DEAD"     # end -35%
    tk3 = {"px": 1.0e-4, "ts": 0.0, "peak_px": 1.1e-4, "peak_ts": 0.0,
           "last_px": 1.0e-4, "mcap": 3e5, "liq": 8e4, "verdict": None}
    assert sfa._verdict(tk3, 100.0) is None       # belum 48j → pending
    assert sfa._verdict(tk3, 49 * 3600.0) == "FLAT"  # 48j lewat → FLAT


def test_tick_updates_price_and_verdict(tmp_path):
    """Price-path: kandidat lama ter-update dari bar terakhir & divonis.

    [K178-fix 15/11] close = kolom 4 (bar [ts,o,h,l,c,vol]); bug lama baca
    kolom 5 (VOLUME) → verdict WIN palsu (kasus 0xedb515 +18,1 miliar %).
    """
    p = _fresh(tmp_path)
    st = _St(mcap=300_000.0, liq=80_000.0, last_px=1.0e-4)
    sfa.observe_blocked_alt(_Cfg(), st, "0xabc7", "TEST", "B_MOMENTUM",
                            1.4, 8.0, ev_price=1.0e-4, ts=1000.0)
    # close bar naik kuat (+60% di kolom 4) → peak WIN saat tick berikut
    st2 = _St(mcap=300_000.0, liq=80_000.0,
              bars=[(0, 1.0e-4, 1.7e-4, 0.9e-4, 1.7e-4, 123.0)])
    sfa._tick_prices(st2, "0xabc7", 2000.0)
    rows = [json.loads(l) for l in p.read_text(encoding="utf-8").strip().splitlines()]
    assert any(r["event"] == "VERDICT" and r["verdict"] == "WIN" for r in rows), rows


def test_tick_ignores_volume_column(tmp_path):
    """[K178 15/11] Regresi kolom: volume BESAR di kolom 5 + close FLAT di
    kolom 4 TIDAK boleh memicu WIN (bug lama: vol dibaca sbg px)."""
    _fresh(tmp_path)
    st = _St(mcap=300_000.0, liq=80_000.0, last_px=1.0e-4)
    sfa.observe_blocked_alt(_Cfg(), st, "0xabc8", "TEST", "B_MOMENTUM",
                            1.4, 8.0, ev_price=1.0e-4, ts=1000.0)
    # close = entry (kolom 4 flat), volume = 90x px (kolom 5) — pola kasus 0xedb515
    st2 = _St(mcap=300_000.0, liq=80_000.0,
              bars=[(0, 1.0e-4, 1.0e-4, 1.0e-4, 1.0e-4, 9.0e-3)])
    sfa._tick_prices(st2, "0xabc8", 2000.0)
    assert sfa.TRACK["0xabc8"]["verdict"] is None          # belum 48j → pending
    assert sfa.TRACK["0xabc8"]["peak_px"] <= 1.0e-4 * 1.01  # peak TIDAK 90x


def test_config_flag_default_on():
    assert RegimeConfig().shadow_floor_alt_enabled is True


def test_wiring_callsite_single():
    """Wiring statis: call-site observe_blocked_alt tepat 1, di dalam blok floor gate."""
    hits = re.findall(r"from \.shadow_floor_alt import observe_blocked_alt", _SRC)
    assert len(hits) == 1, f"call-site K147 harus 1, dapat {len(hits)}"
    assert "shadow_floor_alt_enabled" in open(os.path.join(
        os.path.dirname(__file__), "..", "src", "regime", "config.py"),
        encoding="utf-8").read()
