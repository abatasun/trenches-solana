# -*- coding: utf-8 -*-
"""K96 tests — harga entry (bar/pool feed) vs harga TOKEN independen (GMGN).

Kasus nyata 06/10: 0x385f4f8ae47651ce5f58f5265395a669f8281e18 (pool v4 quote AMC).
- BUY tercatat $2.77919613 (satuan harga QUOTE pool AMC)
- harga token sebenarnya (GMGN info, 19s sebelum BUY) $0.017489233
- SELL live 114s kemudian @ $0.01741 → jurnal -99,37% (-$993,74) PALSU
K43/K29 lolos karena bar DAN live px sama-sama dari feed pool yg salah.
K96 membandingkan dgn sumber BEDA → rasio 158,9x → blok BUY.

Pure test (px_ref di-inject; tanpa network/cache).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine
from regime.base import Event

BAND = (engine.K96_BAND_LO, engine.K96_BAND_HI)


def _buy(price, regime="D_MIGRATED"):
    return Event(kind="BUY", price=price, usd=1000.0, regime=regime)


# ---------- kasus asli ----------

def test_kasus_0x385f4f_diblok():
    """0x385f4f: bar $2.77919613 vs token $0.017489233 (158,9x) → NOTE skip."""
    ev = engine._apply_k96_token_px_gate(_buy(2.77919613), None,
                                         px_ref=0.017489233)
    assert ev.kind == "NOTE"
    assert "K96" in ev.msg
    assert "0x385f4f" in ev.msg


def test_rasio_sesuai_harga_token_lolos():
    """Setelah koreksi: entry = harga token ($0.0175) → lolos."""
    ev = engine._apply_k96_token_px_gate(_buy(0.017489), None,
                                         px_ref=0.017489233)
    assert ev.kind == "BUY"


# ---------- toleransi normal ----------

def test_deviasi_wajar_lolos():
    """Bar 4h bisa lebih tua dari harga info → drift 2x masih wajar."""
    for ratio in (0.5, 0.75, 1.0, 1.8, 3.0):
        ev = engine._apply_k96_token_px_gate(_buy(0.4 * ratio), None, px_ref=0.4)
        assert ev.kind == "BUY", f"ratio {ratio} harus lolos"


def test_band_atas_bawah_diblok():
    assert engine._apply_k96_token_px_gate(_buy(0.4 * 4.5), None, px_ref=0.4).kind == "NOTE"
    assert engine._apply_k96_token_px_gate(_buy(0.4 * 0.2), None, px_ref=0.4).kind == "NOTE"


# ---------- fail-open & non-BUY ----------

def test_tanpa_pembanding_fail_open():
    """Cache GMGN kosong → JANGAN blok entry (K96 bukan gate keras)."""
    ev = engine._apply_k96_token_px_gate(_buy(2.77919613), None)  # px_ref None
    assert ev.kind == "BUY"


def test_px_ref_nol_atau_none_fail_open():
    for px in (None, 0.0, -1.0):
        ev = engine._apply_k96_token_px_gate(_buy(0.5), None, px_ref=px)
        assert ev.kind == "BUY"


def test_sell_dan_note_lolos():
    sell = Event(kind="SELL", price=2.78, outcome_pct=-99.0)
    note = Event(kind="NOTE", price=2.78, msg="skip")
    assert engine._apply_k96_token_px_gate(sell, None, px_ref=0.0175) is sell
    assert engine._apply_k96_token_px_gate(note, None, px_ref=0.0175) is note


def test_harga_entry_kosong_lolos():
    assert engine._apply_k96_token_px_gate(_buy(0.0), None, px_ref=0.4).kind == "BUY"


# ---------- helper cache (monkeypatch, tanpa file/API) ----------

def test_token_price_cached_baca_cache(monkeypatch):
    from trenches import gmgn_enrich
    fake = {"info|robinhood:0x385f4f8ae47651ce5f58f5265395a669f8281e18":
            {"ts": 1791256670.1,
             "data": {"price": {"price": "0.017489233"}}}}
    monkeypatch.setattr(gmgn_enrich, "_cache_all", lambda: fake)
    px, ts = gmgn_enrich.token_price_cached(
        "0x385f4f8ae47651ce5f58f5265395a669f8281e18")
    assert abs(px - 0.017489233) < 1e-12
    assert ts == 1791256670.1


def test_token_price_cached_miss(monkeypatch):
    from trenches import gmgn_enrich
    monkeypatch.setattr(gmgn_enrich, "_cache_all", lambda: {})
    px, ts = gmgn_enrich.token_price_cached("0xdeadbeef")
    assert px is None and ts == 0.0


def test_gmgn_px_dua_format():
    from trenches import gmgn_enrich
    assert gmgn_enrich._gmgn_px({"price": "1.5"}) == 1.5
    assert gmgn_enrich._gmgn_px("2.5") == 2.5
    assert gmgn_enrich._gmgn_px(None) is None


# ---------- jejak audit utk entry yg lolos tapi agak jauh ----------

def test_lolos_rasio_jauh_dicatat_di_msg():
    """Rasio 2x (masih dlm band) → entry lolos TAPI msg diberi jejak px_ref."""
    ev = engine._apply_k96_token_px_gate(_buy(0.8), None, px_ref=0.4)
    assert ev.kind == "BUY"
    assert "K96 px_ref" in ev.msg and "2.00x" in ev.msg


def test_lolos_rasio_dekat_tanpa_jejak():
    ev = engine._apply_k96_token_px_gate(_buy(0.42), None, px_ref=0.4)
    assert ev.kind == "BUY" and "K96" not in ev.msg
