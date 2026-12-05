"""K172-regime shadow_downtrend — test unit offline.
Mock di level data (fixture TokenState deterministik), tanpa API, tanpa engine.
Regresi: skor 0-3 murni dari TokenState; observe() fail-open & log-only.
"""
import importlib
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(r"D:\bots\trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime.state import TokenState  # noqa: E402
from regime import shadow_downtrend as sdt  # noqa: E402


def _bar(c, o=None, h=None, l=None, v=100.0, ts=None):
    c = float(c)
    o = float(o) if o is not None else c
    h = float(h) if h is not None else max(o, c) * 1.01
    l = float(l) if l is not None else min(o, c) * 0.99
    return [float(ts or time.time()), o, h, l, c, v]


def _st(bars, holders_hist=None, mcap=200_000.0, liq=50_000.0):
    return TokenState(
        token="0x" + "ab" * 20, symbol="TEST", pool_address="0x" + "cd" * 20,
        now_ts=time.time(), pool_created_ts=time.time() - 86400,
        mcap_usd=mcap, liquidity_usd=liq, migrated=False,
        bars_4h=list(bars),
        holders_history=list(holders_hist or []),
        liq_history=[liq] * 5,
    )


class _Cfg:
    shadow_downtrend_enabled = True


def test_score_nol_uptrend_momentum():
    # naik berurutan + dekat peak + holders naik + vol naik → 0
    bars = [_bar(10), _bar(11), _bar(12), _bar(13), _bar(14)]
    st = _st(bars, holders_hist=[100, 110, 120, 130])
    d = sdt.downtrend_score(st)
    assert d["score"] == 0 and d["s_struct"] == 0 and d["s_demand"] == 0


def test_score_tiga_dist_full():
    # 3 close turun + retrace >=30% + demand mati → 3
    bars = [_bar(20), _bar(16), _bar(12), _bar(9), _bar(7)]
    st = _st(bars, holders_hist=[300, 250, 200, 150])
    d = sdt.downtrend_score(st)
    assert d["s_struct"] == 1 and d["s_retrace"] == 1 and d["s_demand"] == 1
    assert d["score"] == 3
    assert d["retrace_pct"] is not None and d["retrace_pct"] <= -30.0


def test_score_dua_bukan_tiga():
    # struktur turun + retrace dalam, tapi holders masih naik → 2
    bars = [_bar(20), _bar(15), _bar(12), _bar(10), _bar(9)]
    st = _st(bars, holders_hist=[100, 120, 140, 160])
    d = sdt.downtrend_score(st)
    assert d["score"] == 2 and d["s_demand"] == 0


def test_score_satuhanyaretrace():
    # struktur naik kembali, holders naik → hanya retrace >=30% → 1
    # (peak = high bar pertama 10.1; close akhir 7 → retrace ~-30.7%)
    bars = [_bar(10), _bar(8), _bar(9), _bar(9.5), _bar(7)]
    st = _st(bars, holders_hist=[100, 110, 120, 130])
    d = sdt.downtrend_score(st)
    assert d["score"] == 1 and d["s_struct"] == 0 and d["s_demand"] == 0
    assert d["retrace_pct"] is not None and d["retrace_pct"] <= -30.0


def test_score_bars_kurang():
    st = _st([_bar(10), _bar(9)])
    d = sdt.downtrend_score(st)
    assert d["score"] in (0, 1)  # struktur tak bisa dinilai; retrace mungkin


def test_observe_log_only_failopen(tmp_path, monkeypatch):
    # PATH dialihkan ke tmp; enabled=True → baris tertulis dgn field lengkap
    monkeypatch.setattr(sdt, "PATH", tmp_path / "dt.jsonl")
    bars = [_bar(20), _bar(16), _bar(12), _bar(9), _bar(7)]
    st = _st(bars, holders_hist=[300, 250, 200, 150])
    row = sdt.observe(_Cfg(), st, "0x" + "ab" * 20, "TEST", "C_POSTPUMP")
    assert row is not None and row["score"] == 3 and row["regime"] == "C_POSTPUMP"
    lines = (tmp_path / "dt.jsonl").read_text(encoding="utf-8").strip().splitlines()
    data = json.loads(lines[-1])
    assert data["event"] == "SCORE" and data["token16"] == "0x" + "ab" * 20


def test_observe_disabled_tak_tulis(tmp_path, monkeypatch):
    monkeypatch.setattr(sdt, "PATH", tmp_path / "dt.jsonl")
    cfg = _Cfg()
    cfg.shadow_downtrend_enabled = False
    st = _st([_bar(3), _bar(2), _bar(1)])
    assert sdt.observe(cfg, st, "0x" + "ab" * 20, "TEST", "C_POSTPUMP") is None
    assert not (tmp_path / "dt.jsonl").exists()


def test_observe_state_rusak_tak_raise(tmp_path, monkeypatch):
    # fail-open: state aneh tidak boleh raise
    monkeypatch.setattr(sdt, "PATH", tmp_path / "dt.jsonl")
    st = _st([])
    st.bars_4h = None
    st.holders_history = None
    row = sdt.observe(_Cfg(), st, "0x" + "ab" * 20, "TEST", "B_MOMENTUM")
    assert row is not None and row["score"] == 0


def test_engine_hook_teks():
    # hook di engine ada & log-only (pola try/except)
    src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
    assert "shadow_downtrend import observe" in src
    assert "_sdt_observe(cfg, st" in src


def test_config_flag_ada():
    src = (ROOT / "src" / "regime" / "config.py").read_text(encoding="utf-8")
    assert "shadow_downtrend_enabled: bool = True" in src


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
