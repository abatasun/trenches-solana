# -*- coding: utf-8 -*-
"""FIX-C test (13/10) — celah registrasi registry K85 (real-time SL watch).

Latar: registry `_K85_OPEN` (dipakai thread `_k85_watch_loop`, interval 180s)
DULU hanya diisi di event BUY. Akibatnya posisi hasil RESTORE pasca-restart
tidak pernah masuk registry → monitor SL real-time melewatinya; posisi
warisan cuma dijaga jalur bar 4 jam + K13. Kasus f05bcf: entry 09/10
05:10 → exit 12/10 08:21 = −80,22% (SL $0,00012588 ditembus, tak ada
penutupan real-time).

Kontrak: helper `_k85_register(token16, token_full, st, strat, meta, src)`
murni & defensif + dipanggil di jalur cycle (dan saat handover exit-only).
"""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from regime import engine

TOKEN = "0xf05bcf94c8c020e43de8927b491c6be8b96777e3"
TK16 = TOKEN[:16]


def _strat(price=0.00015735, sl=0.00012588, peak=0.00018069, trail=0.2, bars=17):
    pos = types.SimpleNamespace(price=price, sl_px=sl, trail_peak=peak,
                                trail_pct=trail, bars=bars, max_bars=42)
    return types.SimpleNamespace(pos=pos, regime="D_MIGRATED")


def _st(shadow_pos=None, liquidity_usd=11_000.0):
    return types.SimpleNamespace(token=TOKEN, symbol="f05bcf", shadow_pos=shadow_pos,
                                 liquidity_usd=liquidity_usd, strategy_pos=None)


@pytest.fixture(autouse=True)
def _isolasi_registry(monkeypatch):
    """Registry global engine tidak boleh tercemar antar-tes (thread lain pakai)."""
    monkeypatch.setattr(engine, "_K85_OPEN", {})


def test_register_posisi_restore():
    """Posisi hasil restore → masuk registry dgn objek & metadata yang benar."""
    st, strat = _st(), _strat()
    ok = engine._k85_register(TK16, st.token, st, strat, {"symbol": "f05bcf"}, src="cycle")
    assert ok is True
    e = engine._K85_OPEN[TK16]
    assert e["st"] is st and e["strat"] is strat
    assert e["token_full"] == TOKEN
    assert e["meta"]["symbol"] == "f05bcf"
    assert e["k85_src"] == "cycle"
    # registry ini yang dibaca thread K85 → posisi benar-benar terpantau
    assert e["strat"].pos.sl_px == pytest.approx(0.00012588)


def test_lane_shadow_tidak_didaftar():
    """Lane shadow (st.shadow_pos) TIDAK boleh masuk jalur exit nyata."""
    st = _st(shadow_pos={"price": 1.0})
    assert engine._k85_register(TK16, TOKEN, st, _strat(), {"symbol": "SHADOW"}) is False
    assert engine._K85_OPEN == {}


def test_posisi_kosong_tidak_didaftar():
    """Strategi tanpa posisi → False (registry hanya utk posisi hidup)."""
    strat = types.SimpleNamespace(pos=None, regime="D_MIGRATED")
    assert engine._k85_register(TK16, TOKEN, _st(), strat) is False
    assert engine._K85_OPEN == {}


def test_token_tidak_valid_tidak_didaftar():
    """token16 pendek / token_full bukan 42 char → False (jangan ngarang entry)."""
    st, strat = _st(), _strat()
    assert engine._k85_register("", TOKEN, st, strat) is False
    assert engine._k85_register("0xabc", TOKEN, st, strat) is False
    assert engine._k85_register(TK16, "0xdead", st, strat) is False
    assert engine._k85_register(TK16, None, st, strat) is False
    assert engine._K85_OPEN == {}


def test_tidak_pernah_raise_utk_input_sampah():
    """Kontrak defensif: input aneh tidak boleh melempar (engine jangan crash)."""
    for bad_st in (None, types.SimpleNamespace(), object()):
        for bad_strat in (None, object(), 0):
            assert engine._k85_register("x" * 16, TOKEN, bad_st, bad_strat) in (True, False)


def test_idempoten_overwrite():
    """Daftar berulang tiap cycle → 1 entry (overwrite), bukan menumpuk."""
    st = _st()
    s1, s2 = _strat(), _strat()
    assert engine._k85_register(TK16, TOKEN, st, s1, src="cycle") is True
    assert engine._k85_register(TK16, TOKEN, st, s2, src="handover") is True
    assert len(engine._K85_OPEN) == 1
    assert engine._K85_OPEN[TK16]["strat"] is s2
    assert engine._K85_OPEN[TK16]["k85_src"] == "handover"


def test_wiring_registrasi_di_jalur_cycle():
    """Guard anti-regresi: registrasi wajib ada di jalur cycle (setelah blok
    'strategy instance per token', sebelum bar diproses) — bukan hanya di BUY."""
    src = open(os.path.join(os.path.dirname(__file__), "..", "src", "regime",
                            "engine.py"), encoding="utf-8").read()
    i = src.index("# [FIX-C 13/10] CELAH REGISTRASI K85")
    j = src.index("# feed bar terakhir (bar tertutup terbaru)")
    assert i < j, "blok registrasi harus SEBELUM pemrosesan bar"
    blok = src[i:j]
    assert "_k85_register(_tk16" in blok
    assert 'src="cycle"' in blok
    # handover regime change juga menunjuk ulang registry ke objek exit-only
    assert 'src="handover"' in src
    # jalur BUY lama tetap ada (tidak dihapus oleh FIX-C)
    assert 'if ev.kind == "BUY" and not _sh_on:' in src


def test_helper_gard_lane_shadow_ada_di_badan_helper():
    """Guard shadow harus di dalam helper (satu pintu), bukan cuma di pemanggil."""
    src = open(os.path.join(os.path.dirname(__file__), "..", "src", "regime",
                            "engine.py"), encoding="utf-8").read()
    h = src.index("def _k85_register")
    hb = src[h:src.index("def _k85_fetch_price")]
    assert 'getattr(st, "shadow_pos", None)' in hb
    assert "except Exception" in hb
