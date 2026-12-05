# -*- coding: utf-8 -*-
"""Unit test K208 seller_exhaustion — PATH SANDBOX (bukan jsonl produksi).
Pitfall K204 29/11: test yang menulis jsonl produksi = polusi data."""
import json
import time

import pytest

from regime import seller_exhaustion as M


@pytest.fixture(autouse=True)
def _sandbox(tmp_path, monkeypatch):
    # arahkan SEMUA output module ke sandbox sebelum dipakai
    monkeypatch.setattr(M, "PATH", tmp_path / "k208_UNITTEST.jsonl")
    monkeypatch.setattr(M, "FLOW_PATH", tmp_path / "k208_flow_UNITTEST.json")
    M.reset()
    yield


class _Cfg:
    seller_exhaustion_enabled = True


def _rows():
    return [json.loads(l) for l in M.PATH.read_text(encoding="utf-8").splitlines()]


def test_flow_aggregates_and_persists():
    trades = [
        {"timestamp": time.time() - 60, "base_address": "0x" + "a" * 40,
         "base_token": {"symbol": "AAA"}, "side": "buy",
         "amount_usd": 500, "maker": "0xW1"},
        {"timestamp": time.time() - 30, "base_address": "0x" + "A" * 40,
         "base_token": {"symbol": "AAA"}, "side": "sell",
         "amount_usd": 100, "maker": "0xW2"},
        {"timestamp": time.time() - 10, "base_address": "0x" + "0" * 40,  # burn → skip
         "base_token": {"symbol": "X"}, "side": "buy", "amount_usd": 9},
    ]
    n = M.observe_flow(trades)
    assert n == 1
    rows = _rows()
    fl = [r for r in rows if r["event"] == "flow"]
    assert len(fl) == 1
    assert fl[0]["buy_usd"] == 500.0 and fl[0]["sell_usd"] == 100.0
    assert fl[0]["sellers"] == 1 and fl[0]["buyers"] == 1
    assert abs(fl[0]["bs_ratio"] - 5.0) < 1e-6
    # persist: file flow ada & berisi token (key = token16)
    assert ("0x" + "a" * 16) in json.loads(M.FLOW_PATH.read_text(encoding="utf-8")) or \
        any(k.startswith("0x" + "a" * 14) for k in
            json.loads(M.FLOW_PATH.read_text(encoding="utf-8"))), \
        json.loads(M.FLOW_PATH.read_text(encoding="utf-8")).keys()


def test_cand_snapshot_and_score():
    M._FLOW["0xabc0000000000000"] = {"ts": time.time() - 600, "buy": 900.0,
                                     "sell": 300.0, "n_sellers": 2,
                                     "n_buyers": 5, "d_sellers": -1,
                                     "d_buyers": 2, "cvd": 600.0,
                                     "cvd_flip": True, "px": 0.001}
    row = M.observe_candidate(_Cfg(), "0xabc0000000000000", "AAA", "B_MOMENTUM",
                              holders_delta=12, vol_ratio=1.2, liq_usd=80_000,
                              mcap_usd=250_000, live_px=0.001)
    assert row is not None and row["event"] == "cand"
    assert row["bs_ratio"] == 3.0
    # v2: d_sel -1, d_buy 2, cvd 600>0, cvd_flip True → komponen tsb masuk
    assert row["has_signal"] is True
    # skor: bs30+d_sell20+d_hold10+vr10+liq10+cvd10+d_buy5 = 95
    # (absorb 0 — sell $300 < ABSORB_MIN_SELL_USD $2.000 → jujur kosong)
    assert row["se_score"] == 95.0
    assert M._CAND["0xabc0000000000000"]["score"] == 95.0


def test_absorption_proxy():
    # sell besar $5k, harga cuma geser 0.5% → absorption
    M._FLOW["0xacc0000000000000"] = {"ts": time.time() - 600, "buy": 1200.0,
                                     "sell": 5000.0, "n_sellers": 3,
                                     "n_buyers": 4, "px": 0.001}
    row = M.observe_candidate(_Cfg(), "0xacc0000000000000", "ABS", "C_POSTPUMP",
                              live_px=0.001005)
    assert row["absorb"] is True
    assert row["px_move_pct"] == 0.5
    assert row["has_signal"] is False  # bs<1.5 → bukan sinyal penuh


def test_se_score_v2_components():
    # komponen v2 diuji satuan: cvd flip doang, tanpa bs
    s = M.se_score(None, None, None, None, None, cvd=-5, cvd_flip=True)
    assert s == M._W_CVD
    s2 = M.se_score(2.0, -1, 5, 1.0, 40_000, cvd=100, delta_buyers=3,
                    absorb=True)
    assert s2 == 100.0  # 30+20+10+10+10+10+5+5
    # cap 100
    s3 = M.se_score(2.0, -1, 5, 1.0, 40_000, cvd=100, cvd_flip=True,
                    delta_buyers=3, absorb=True)
    assert s3 == 100.0


def test_disabled_flag_noop():
    class Off:
        seller_exhaustion_enabled = False
    assert M.observe_candidate(Off(), "0xabc0000000000000", "A", "X") is None
    assert M.observe_price(Off(), "0xabc0000000000000", 1.0) is None


def test_pair_forward_net_cost():
    tok = "0xdef0000000000000"
    now = time.time()
    M._CAND[tok] = {"ts": now - 30 * 3600, "score": 90.0, "signal": True,
                    "regime": "B_MOMENTUM", "entry_px": 0.001,
                    "symbol": "BBB", "await_px": True}
    row = M.observe_price(_Cfg(), tok, 0.001109)  # +10.9% gross, net -0.9 cost
    assert row is not None and row["event"] == "pair"
    assert row["fwd_ret_pct"] == 10.0
    # idempotent: paired → tak dipasang lagi
    assert M.observe_price(_Cfg(), tok, 0.002) is None


def test_pair_outside_age_window_ignored():
    tok = "0x9990000000000000"
    M._CAND[tok] = {"ts": time.time() - 5 * 3600, "score": 10.0, "signal": False,
                    "regime": "A_EARLY", "entry_px": 0.001, "symbol": "C",
                    "await_px": True}
    assert M.observe_price(_Cfg(), tok, 0.002) is None  # < 20j


def test_failopen_never_raises(monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(M, "_write", _boom)
    # tidak boleh raise walau write meledak
    assert M.observe_candidate(_Cfg(), "0xfff0000000000000", "Z", "X") is None or True
    M._FLOW["0xfff0000000000000"] = {"ts": time.time(), "buy": 10.0, "sell": 5.0,
                                     "n_sellers": 1, "n_buyers": 1}
    c = M._CAND.get("0xfff0000000000000")
    # observe_candidate tadi return None krn write gagal → CAND tak terisi; ok.
    assert M.observe_price(_Cfg(), "0xnope", 1.0) is None
