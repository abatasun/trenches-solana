# -*- coding: utf-8 -*-
"""[K218 01/12] Unit test gpt_entry_shadow — WAJIB sandbox PATH + STATE_PATH.

Pitfall K204 (berlaku sama): test yang menulis jsonl/STATE produksi = polusi
data vonis. Patch PATH & STATE_PATH ke sandbox SEBELUM import/use modul.
"""
import os
import sys
import json
import time
import tempfile
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import gpt_entry_shadow as M  # noqa: E402

_sandbox = os.path.join(tempfile.gettempdir(), "regime_gpt_entry_UNITTEST.jsonl")
_sstate = os.path.join(tempfile.gettempdir(), "regime_gpt_entry_UNITTEST_state.json")
M.PATH = type(M.PATH)(_sandbox)
M.STATE_PATH = type(M.PATH)(_sstate)
for p in (_sandbox, _sstate):
    if os.path.exists(p):
        os.remove(p)

CFG = SimpleNamespace(gpt_entry_shadow_enabled=True)
CFG_OFF = SimpleNamespace(gpt_entry_shadow_enabled=False)


def _read():
    if not os.path.exists(_sandbox):
        return []
    with open(_sandbox, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def _mkst(closes, liq=50_000.0, holders_delta=100):
    """Fake TokenState: bars_4h naik-monoton + liq + holders_delta."""
    bars = []
    px = closes[0]
    for i, c in enumerate(closes):
        o = px
        h = max(o, c) * 1.001
        l = min(o, c) * 0.999
        bars.append([float(i * 14400), o, h, l, c, 50_000.0])
        px = c
    st = SimpleNamespace(bars_4h=bars, liquidity_usd=liq)
    return st, holders_delta


def _reset():
    M.reset()
    for p in (_sandbox, _sstate):
        if os.path.exists(p):
            os.remove(p)
    try:
        from regime import whale_top10 as Wt
        Wt._CACHE.clear()
    except Exception:
        pass


def test_flag_off_silent():
    _reset()
    st, hd = _mkst([1.0 + 0.01 * i for i in range(20)])
    M.observe(CFG_OFF, st, "tokflagoff", "T", 1.20, holders_delta=hd)
    assert _read() == []
    print("PASS flag off = tanpa baris")


def test_no_signal_without_vr_feed():
    """Tanpa feed VR mikro (K215) → tidak ada stage B → tidak ada would_buy."""
    _reset()
    st, hd = _mkst([1.0 + 0.01 * i for i in range(20)])
    M.observe(CFG, st, "toknovr", "T", 1.20, holders_delta=hd)
    assert _read() == []
    print("PASS tanpa VR = tidak ada sinyal")


def test_stage_b_then_would_buy_breakout():
    """VR+bs kuat → stage B; harga break resistance (anti-chase ok) → would_buy A&B."""
    _reset()
    now = time.time()
    # bars: naik rapi, 3 closed bar terakhir membentuk resistance di ~1.20
    closes = [1.0, 1.05, 1.10, 1.15, 1.18, 1.20, 1.19, 1.20, 1.20, 1.20,
              1.20, 1.20, 1.20, 1.20, 1.20, 1.20, 1.20, 1.20]
    st, hd = _mkst(closes, holders_delta=250)
    # feed VR mikro: bs 1.8, vr 2.4, sell lemah (exhaustion) → skor tinggi
    M.ingest_vr({"token16": "tokgood", "ts": now,
                 "vr_1m_20m": 2.4, "bs_1m": 1.8,
                 "vsell_1m": 100.0, "vol_20m": 20 * 1000.0})
    live = 1.23  # > resistance 1.20, <= 1.20*1.05
    M.observe(CFG, st, "tokgood", "GOOD", live, holders_delta=hd, ts=now)
    ev = _read()
    stages = [e for e in ev if e["event"] == "stage"]
    buys = [e for e in ev if e["event"] == "would_buy"]
    assert any(s["stage"] == "B" for s in stages), stages
    engs = {b["engine"] for b in buys}
    assert engs == {"a", "b"}, buys
    for b in buys:
        assert b["alloc_starter"] == M.REF_USD * 0.30
        assert b["cov"] is not None and b["cov"] <= 1.0
    # tanpa data whale (cache K212 kosong) → skor 75 → starter-only (jujur)
    assert all(b["alloc_addon"] == 0.0 for b in buys), \
        "tanpa whale cov skor<80 → starter only"

    # whale akumulasi (cache K212 terisi) → skor naik → full alloc 30/70
    try:
        from regime import whale_top10 as Wt
        Wt._CACHE["tokgood"] = {"ts": now, "top10": 0.42, "age": 0.0,
                                "delta": 6.0, "whale_exit": False}
    except Exception:
        pass
    # reset fase agar would_buy kedua boleh dicatat
    M._STATE.pop("a:tokgood", None)
    M._STATE.pop("b:tokgood", None)
    M.ingest_vr({"token16": "tokgood", "ts": now + 60,
                 "vr_1m_20m": 2.4, "bs_1m": 1.8,
                 "vsell_1m": 100.0, "vol_20m": 20 * 1000.0})
    M.observe(CFG, st, "tokgood", "GOOD", live, holders_delta=hd, ts=now + 60)
    buys2 = [e for e in _read() if e["event"] == "would_buy"]
    full = [b for b in buys2 if b["alloc_addon"] > 0]
    assert full, f"whale cov + skor>=80 harus full alloc: {buys2}"
    for b in full:
        assert b["alloc_addon"] == M.REF_USD * 0.70
    print(f"PASS stage B → would_buy A/B ({len(buys)}+{len(full)} baris, "
          f"starter→full saat whale cov)")


def test_distribution_blocks_entry():
    """bs < 0.65 saat breakout → tidak ada would_buy."""
    _reset()
    now = time.time()
    closes = [1.0 + 0.01 * i for i in range(20)]
    st, hd = _mkst(closes, holders_delta=100)
    M.ingest_vr({"token16": "tokdist", "ts": now,
                 "vr_1m_20m": 2.0, "bs_1m": 0.5,
                 "vsell_1m": 900.0, "vol_20m": 20 * 100.0})
    M.observe(CFG, st, "tokdist", "DIST", 1.25, holders_delta=hd, ts=now)
    buys = [e for e in _read() if e["event"] == "would_buy"]
    assert buys == []
    print("PASS bs<0.65 = blok (distribusi)")


def test_chase_blocked():
    """Breakout jauh (>5% di atas resistance) → anti-chase memblok."""
    _reset()
    now = time.time()
    closes = [1.0, 1.05, 1.10, 1.15, 1.20, 1.20, 1.20, 1.20, 1.20, 1.20,
              1.20, 1.20, 1.20, 1.20, 1.20, 1.20, 1.20, 1.20]
    st, hd = _mkst(closes, holders_delta=100)
    M.ingest_vr({"token16": "tokchase", "ts": now,
                 "vr_1m_20m": 2.4, "bs_1m": 1.8,
                 "vsell_1m": 100.0, "vol_20m": 20 * 1000.0})
    M.observe(CFG, st, "tokchase", "CHASE", 1.40, holders_delta=hd, ts=now)
    buys = [e for e in _read() if e["event"] == "would_buy"]
    assert buys == []
    print("PASS live > resistance*1.05 = anti-chase blok")


def test_pair_after_24h():
    """would_buy dipasangkan setelah 24-72j dengan fwd_ret NET cost."""
    _reset()
    now = time.time()
    closes = [1.0, 1.05, 1.10, 1.15, 1.18, 1.20, 1.19, 1.20, 1.20, 1.20,
              1.20, 1.20, 1.20, 1.20, 1.20, 1.20, 1.20, 1.20]
    st, hd = _mkst(closes, holders_delta=250)
    M.ingest_vr({"token16": "tokpair", "ts": now,
                 "vr_1m_20m": 2.4, "bs_1m": 1.8,
                 "vsell_1m": 100.0, "vol_20m": 20 * 1000.0})
    M.observe(CFG, st, "tokpair", "PAIR", 1.23, holders_delta=hd, ts=now)
    n_open = sum(len(v) for v in M._OPEN.values())
    assert n_open >= 2, M._OPEN
    # +25 jam, harga +10%
    M._maybe_pair(CFG, "tokpair", 1.23 * 1.10, now + 25 * 3600)
    pairs = [e for e in _read() if e["event"] == "pair"]
    assert pairs, "harus ada pair"
    for p in pairs:
        exp = round((1.10 - 1) * 100 - M.COST_PCT, 2)
        assert abs(p["fwd_ret_pct"] - exp) < 0.01, p
    assert "tokpair" not in M._OPEN, "pair lalu bersih"
    print(f"PASS pairing 24-72j ({len(pairs)} baris, fwd NET)")


def test_failopen_never_raises():
    """Data busuk apa pun → tak raise (fail-open kontrak)."""
    _reset()
    st = SimpleNamespace(bars_4h=None, liquidity_usd=None)
    M.observe(CFG, st, "tokbad", "BAD", None, holders_delta=None)
    M.observe(CFG, st, "tokbad2", "BAD", float("nan"), holders_delta="x")
    st2 = SimpleNamespace(bars_4h=[[1, 2]], liquidity_usd="abc")
    M.observe(CFG, st2, "tokbad3", "BAD", 1.0, holders_delta=object())
    M._maybe_pair(CFG, "tokbad3", "bukan-harga", time.time())
    assert _read() == []
    print("PASS fail-open: data busuk tidak raise, tidak menulis")
