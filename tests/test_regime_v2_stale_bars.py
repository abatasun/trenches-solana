# -*- coding: utf-8 -*-
"""K9 fix test — stale-bars gate: entry baru DIBLOK bila bar 4h terakhir basi.

Bug riil 01/09: 0x714442 dieksekusi entry padahal bars_4h state stale 104,6 jam
(kline fetch gagal berulang → fallback 'pakai bars lama'). Keputusan entry
'dekat peak, demand hidup' dibuat dari konteks basi → SL -38,7% dalam 30 menit.

Gate (level K7, safety bukan tuning):
  - BUY event + bar 4h terakhir lebih tua dari STALE_S (6 jam) → NOTE SKIP
  - SELL/NOTE tidak terpengaruh (exit harus selalu jalan)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import time
from regime.engine import _apply_stale_bar_gate, STALE_BAR_S


def _ev(kind="BUY", price=1.0):
    from regime.base import Event
    return Event(kind=kind, price=price, regime="X", msg="test")


def _stale_state(age_s: float):
    """Mock TokenState-like object dengan bar terakhir berumur age_s."""
    class _S:
        pass
    s = _S()
    s.bars_4h = [[time.time() - age_s, 1.0, 1.0, 1.0, 1.0, 100.0]]
    return s


def test_buy_fresh_bar_passes():
    st = _stale_state(age_s=3600)  # 1 jam — fresh
    ev = _apply_stale_bar_gate(_ev("BUY"), st, STALE_BAR_S)
    assert ev.kind == "BUY", "BUY dgn bar fresh tidak boleh diblok"


def test_buy_stale_bar_blocked():
    st = _stale_state(age_s=104.6 * 3600)  # kasus 0x714442
    ev = _apply_stale_bar_gate(_ev("BUY"), st, STALE_BAR_S)
    assert ev.kind == "NOTE", "BUY dgn bar stale harus jadi NOTE SKIP"
    assert "stale" in ev.msg.lower()


def test_stale_msg_label_gecko_sparse():
    """K158: bar_src selain 'prev' = gecko-sparse (pool sepi, bukan fetch gagal)."""
    st = _stale_state(age_s=8 * 3600)
    st.bar_src = "gecko"
    ev = _apply_stale_bar_gate(_ev("BUY"), st, STALE_BAR_S)
    assert ev.kind == "NOTE"
    assert "K158" in ev.msg and "gecko-sparse" in ev.msg
    assert "prev-fallback" not in ev.msg


def test_stale_msg_label_prev_fallback():
    """K158: bar_src='prev' = fallback bar lama (kelas 0x714442, tidak sehat)."""
    st = _stale_state(age_s=8 * 3600)
    st.bar_src = "prev"
    ev = _apply_stale_bar_gate(_ev("BUY"), st, STALE_BAR_S)
    assert ev.kind == "NOTE"
    assert "K158" in ev.msg and "prev-fallback" in ev.msg


def test_stale_msg_label_default_no_bar_src():
    """K158: state tanpa atribut bar_src (mock lama) → default gecko-sparse."""
    st = _stale_state(age_s=8 * 3600)
    ev = _apply_stale_bar_gate(_ev("BUY"), st, STALE_BAR_S)
    assert ev.kind == "NOTE"
    assert "gecko-sparse" in ev.msg


def test_sell_never_blocked():
    st = _stale_state(age_s=200 * 3600)
    ev = _apply_stale_bar_gate(_ev("SELL"), st, STALE_BAR_S)
    assert ev.kind == "SELL", "SELL TIDAK boleh diblok gate apapun"


def test_note_passthrough():
    st = _stale_state(age_s=200 * 3600)
    ev = _apply_stale_bar_gate(_ev("NOTE"), st, STALE_BAR_S)
    assert ev.kind == "NOTE"


def test_no_bars_blocked_for_buy():
    st = _stale_state(age_s=0)
    st.bars_4h = []  # tanpa bar sama sekali
    ev = _apply_stale_bar_gate(_ev("BUY"), st, STALE_BAR_S)
    assert ev.kind == "NOTE", "BUY tanpa bar = tidak ada data → blok"


def test_stale_boundary():
    # 5 detik sebelum 6 jam = masih fresh (bar 4h interval 4j + margin fetch 2j)
    st = _stale_state(age_s=STALE_BAR_S - 5)
    ev = _apply_stale_bar_gate(_ev("BUY"), st, STALE_BAR_S)
    assert ev.kind == "BUY", "bar di bawah boundary harus lolos"
    # 6 jam + 60 detik = stale (epsilon utk waktu eksekusi test)
    st2 = _stale_state(age_s=STALE_BAR_S + 60)
    ev2 = _apply_stale_bar_gate(_ev("BUY"), st2, STALE_BAR_S)
    assert ev2.kind == "NOTE"

def test_live_dev_blocked():
    """Kasus 0x714442 23:42: bar fresh tapi live +63% dari close bar."""
    from regime.engine import _apply_live_dev_gate
    st = _stale_state(age_s=600)  # bar fresh 10 menit
    st.bars_4h[-1][4] = 0.0191    # close bar
    ev = _ev("BUY"); ev.price = 0.0311  # live +63%
    out = _apply_live_dev_gate(ev, st)
    assert out.kind == "NOTE", out
    assert "deviasi" in out.msg


def test_live_dev_ok():
    from regime.engine import _apply_live_dev_gate
    st = _stale_state(age_s=600)
    st.bars_4h[-1][4] = 0.0191
    ev = _ev("BUY"); ev.price = 0.0210  # +10% — dalam batas
    out = _apply_live_dev_gate(ev, st)
    assert out.kind == "BUY", out


def test_live_dev_boundary():
    from regime.engine import _apply_live_dev_gate
    st = _stale_state(age_s=600)
    st.bars_4h[-1][4] = 1.0
    ev = _ev("BUY"); ev.price = 1.15  # tepat 15%
    out = _apply_live_dev_gate(ev, st)
    assert out.kind == "BUY", "tepat 15% masih lolos"
    ev2 = _ev("BUY"); ev2.price = 1.16
    out2 = _apply_live_dev_gate(ev2, st)
    assert out2.kind == "NOTE"


def test_live_dev_sell_passthrough():
    from regime.engine import _apply_live_dev_gate
    st = _stale_state(age_s=600)
    st.bars_4h[-1][4] = 0.0191
    ev = _ev("SELL"); ev.price = 0.009  # deviasi 53% — SELL tetap lolos
    out = _apply_live_dev_gate(ev, st)
    assert out.kind == "SELL"
