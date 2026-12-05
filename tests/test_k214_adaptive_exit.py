# -*- coding: utf-8 -*-
"""[K214 30/11] Unit test adaptive_exit_shadow — WAJIB sandbox PATH.

Pitfall K204: test yang menulis jsonl PRODUKSI = polusi data vonis.
Patch M.PATH ke file sandbox SEBELUM import/use modul.
"""
import os
import sys
import json
import time
import tempfile
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import adaptive_exit_shadow as M  # noqa: E402

# sandbox PATH sebelum apa pun menulis
_sandbox = os.path.join(tempfile.gettempdir(),
                        "regime_adaptive_exit_UNITTEST.jsonl")
M.PATH = type(M.PATH)(_sandbox)
if os.path.exists(_sandbox):
    os.remove(_sandbox)

CFG = SimpleNamespace(adaptive_exit_shadow_enabled=True)
CFG_OFF = SimpleNamespace(adaptive_exit_shadow_enabled=False)


def _read():
    if not os.path.exists(_sandbox):
        return []
    with open(_sandbox, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def _reset_state():
    M.reset()
    if os.path.exists(_sandbox):
        os.remove(_sandbox)
    # bersihkan state flow/whale bila modul sumber ada
    try:
        from regime import seller_exhaustion as S
        S._FLOW.clear()
    except Exception:
        pass
    try:
        from regime import whale_top10 as Wt
        Wt._CACHE.clear()
    except Exception:
        pass


def test_flag_off_silent():
    _reset_state()
    r = M.observe_tick(CFG_OFF, "0xabc", "T", "B_MOMENTUM", 0.95, 1.0)
    assert r is None
    assert _read() == []
    print("PASS flag off = tanpa baris")


def test_no_trigger_healthy():
    _reset_state()
    # bs 2.0 (sehat), whale normal, pnl -1% -> tidak ada trigger
    try:
        from regime import seller_exhaustion as S
        S._FLOW["0xabc"] = {"ts": time.time(), "buy": 2000.0, "sell": 1000.0,
                            "d_sellers": -1, "cvd": 100.0}
        from regime import whale_top10 as Wt
        Wt._CACHE["0xabc"] = {"ts": time.time(), "top10": 0.30, "delta": 1.0,
                              "whale_exit": False}
    except Exception:
        pass
    r = M.observe_tick(CFG, "0xabc", "T", "B_MOMENTUM", 0.99, 1.0)
    assert r is None, r
    print("PASS sehat -> tanpa trigger")


def test_would_sl_press():
    _reset_state()
    from regime import seller_exhaustion as S
    S._FLOW["0xabc"] = {"ts": time.time(), "buy": 500.0, "sell": 1000.0,
                        "d_sellers": 3, "cvd": -100.0}
    r = M.observe_tick(CFG, "0xabc", "T", "B_MOMENTUM", 0.96, 1.0)
    assert r is not None and r["action"] == "would_sl_press", r
    assert r["pnl_bruto_pct"] == -4.0 and r["pnl_net_pct"] == -4.9
    # dedupe: tick lagi sama fase -> tanpa baris baru
    r2 = M.observe_tick(CFG, "0xabc", "T", "B_MOMENTUM", 0.95, 1.0)
    assert r2 is None
    rows = _read()
    assert len(rows) == 1 and rows[0]["event"] == "tick"
    print("PASS T2 would_sl_press + dedupe")


def test_would_exit_dist_override():
    _reset_state()
    from regime import seller_exhaustion as S
    from regime import whale_top10 as Wt
    S._FLOW["0xabc"] = {"ts": time.time(), "buy": 500.0, "sell": 1000.0,
                        "d_sellers": 5}
    Wt._CACHE["0xabc"] = {"ts": time.time(), "top10": 0.20, "delta": -7.0,
                          "whale_exit": True}
    # pnl -1% saja tapi whale+dominance ekstrem -> exit apa pun pnl
    r = M.observe_tick(CFG, "0xabc", "T", "C_POSTPUMP", 0.99, 1.0)
    assert r is not None and r["action"] == "would_exit_dist", r
    assert r["whale_exit"] is True and r["whale_cov"] is True
    print("PASS T4 emergency exit override")


def test_close_cf_delta():
    _reset_state()
    from regime import seller_exhaustion as S
    S._FLOW["0xabc"] = {"ts": time.time(), "buy": 500.0, "sell": 1000.0,
                        "d_sellers": 3}
    M.observe_tick(CFG, "0xabc", "T", "B_MOMENTUM", 0.96, 1.0)  # -4% bruto
    ok = M.observe_close(CFG, "0xabc", "T", "B_MOMENTUM",
                         exit_reason="trailing", outcome_pct=-8.0, usd=10.0)
    assert ok is True
    rows = _read()
    cl = [r for r in rows if r["event"] == "close"]
    assert len(cl) == 1
    assert cl[0]["would_pct"] == -3.0
    assert cl[0]["cf_delta_pp"] == 5.0  # would -3 vs actual -8
    # pop: close kedua tanpa rec -> False (tanpa baris)
    ok2 = M.observe_close(CFG, "0xabc", "T", "B_MOMENTUM", outcome_pct=-2.0)
    assert ok2 is False
    print("PASS close cf_delta +5.0pp")


def test_close_t4_fill_at_condition():
    _reset_state()
    from regime import seller_exhaustion as S
    from regime import whale_top10 as Wt
    S._FLOW["0xabc"] = {"ts": time.time(), "buy": 500.0, "sell": 1000.0}
    Wt._CACHE["0xabc"] = {"ts": time.time(), "top10": 0.20, "delta": -8.0,
                          "whale_exit": True}
    M.observe_tick(CFG, "0xabc", "T", "C_POSTPUMP", 1.03, 1.0)  # +3%
    ok = M.observe_close(CFG, "0xabc", "T", "C_POSTPUMP", outcome_pct=-12.0)
    rows = _read()
    cl = [r for r in rows if r["event"] == "close"]
    assert ok and cl[0]["would_pct"] == 3.0
    assert cl[0]["cf_delta_pp"] == 15.0  # exit di +3 vs actual -12
    print("PASS T4 fill di harga kondisi (+3 vs -12 = +15pp)")


def test_score_override_whale():
    # skor tinggi + whale_exit -> dipatok maks 19 (risk override)
    s, cov = M.compute_score(vol_ratio=3.0, holders_delta=10.0, bs=2.0,
                             exhaustion=True,
                             whale={"whale_exit": True, "delta": -8.0,
                                    "cov": True})
    assert s <= 19.0, s
    print(f"PASS risk override skor {s} <= 19")


def test_coverage_honest():
    s, cov = M.compute_score(vol_ratio=None, holders_delta=None, bs=None,
                             exhaustion=False, whale=None)
    assert s == 0.0 and cov == {"vr": False, "hold": False, "bs": False,
                                "whale": False}
    print("PASS coverage jujur: tanpa data = skor 0")


def test_report():
    _reset_state()
    from regime import seller_exhaustion as S
    S._FLOW["0xabc"] = {"ts": time.time(), "buy": 500.0, "sell": 1000.0}
    M.observe_tick(CFG, "0xabc", "T", "B_MOMENTUM", 0.96, 1.0)
    rep = M.report()
    assert rep["tracked"] == 1 and rep["fired"].get("would_sl_press") == 1
    print("PASS report state")


if __name__ == "__main__":
    test_flag_off_silent()
    test_no_trigger_healthy()
    test_would_sl_press()
    test_would_exit_dist_override()
    test_close_cf_delta()
    test_close_t4_fill_at_condition()
    test_score_override_whale()
    test_coverage_honest()
    test_report()
    print("SEMUA TEST K214 HIJAU (sandbox:", _sandbox, ")")
