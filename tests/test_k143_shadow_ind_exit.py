# -*- coding: utf-8 -*-
"""K143 (04/11) — SHADOW-IND-EXIT: snapshot RSI/PC/vr/bs per BAR utk posisi open.
Log-only, nol gate (pola K139). Kontrak:
  * flag off -> nol tulis; flag on -> 1 baris JSON per (token, bar_ts) dedupe
  * RSI/PC/vr dari bars_4h (formula sama shadow_ind_entry); bs dari DexScreener
    dgn pacing global >=6s (fetch di-mock di test — nol network)
  * fail-open: baris tetap ditulis (bs kosong) bila DS gagal/lewat pacing
  * pos None / token_full kosong -> None (tidak crash)
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime import shadow_ind_exit as sie  # noqa: E402
from regime.config import RegimeConfig  # noqa: E402


class _Pos:
    def __init__(self, price=0.001, bars=2):
        self.price = price
        self.bars = bars


class _ST:
    def __init__(self, bars):
        self.bars_4h = bars


def _bars(closes, vols=None):
    vols = vols or [100.0] * len(closes)
    return [[float(i), c, c, c, c, v] for i, (c, v) in enumerate(zip(closes, vols))]


def _cfg(**kw):
    c = RegimeConfig()
    for k, v in kw.items():
        object.__setattr__(c, k, v)
    return c


def _tmp_path():
    p = Path(tempfile.mkdtemp()) / "shadow_ind_exit.jsonl"
    sie.PATH = p
    return p


def test_flag_off_no_write():
    sie.reset()
    p = _tmp_path()
    c = _cfg(shadow_ind_exit_enabled=False)
    r = sie.observe_bar(c, _ST(_bars([1.0] * 20)), "0xa", "T", "C_POSTPUMP",
                        _Pos(), 0.001, "0xaaa", bar_ts=1000.0)
    assert r is None and not p.exists()


def test_write_and_dedupe_per_bar():
    sie.reset()
    p = _tmp_path()
    c = _cfg()
    st = _ST(_bars([1.0 + 0.01 * i for i in range(20)]))
    sie._ds_fetch = lambda full: {"bs_m5": 1.5, "bs_m15": 2.0, "bs_h1": 1.1, "liq_usd": 50_000.0}
    sie._DS_LAST["ts"] = 0.0
    r1 = sie.observe_bar(c, st, "0xa", "T", "C_POSTPUMP", _Pos(price=1.0),
                         1.05, "0xaaa", bar_ts=1000.0)
    assert r1 is not None and r1["bs_m15"] == 2.0
    assert r1["pnl_pct"] == 5.0  # 1.05/1.0 - 1
    # bar sama = dedupe; bar baru = tulis lagi
    assert sie.observe_bar(c, st, "0xa", "T", "C_POSTPUMP", _Pos(price=1.0),
                           1.05, "0xaaa", bar_ts=1000.0) is None
    r2 = sie.observe_bar(c, st, "0xa", "T", "C_POSTPUMP", _Pos(price=1.0),
                         1.10, "0xaaa", bar_ts=14400.0)
    assert r2 is not None
    lines = p.read_text().splitlines()
    assert len(lines) == 2
    j = json.loads(lines[0])
    assert j["rsi14"] == 100.0  # naik terus -> RSI 100 (vektor Wilder standar)
    assert j["vol_ratio"] is not None


def test_ds_fail_open_and_pacing():
    sie.reset()
    p = _tmp_path()
    c = _cfg()
    st = _ST(_bars([1.0] * 20))
    sie._ds_fetch = lambda full: None  # DS gagal
    sie._DS_LAST["ts"] = 0.0
    r = sie.observe_bar(c, st, "0xa", "T", "D_MIGRATED", _Pos(price=1.0),
                        0.9, "0xaaa", bar_ts=2000.0)
    assert r is not None and r["ds_fetched"] is False and r["bs_m5"] is None
    assert r["pnl_pct"] == -10.0
    # pacing: fetch kedua <6s -> lewat, baris tetap ditulis tanpa bs
    sie._ds_fetch = lambda full: {"bs_m5": 3.0}
    sie._DS_LAST["ts"] = __import__("time").time()
    r2 = sie.observe_bar(c, st, "0xb", "T2", "B_MOMENTUM", _Pos(price=2.0),
                         2.0, "0xbbb", bar_ts=2100.0)
    assert r2 is not None and r2["ds_fetched"] is False


def test_none_pos_no_token_no_crash():
    sie.reset()
    _tmp_path()
    c = _cfg()
    st = _ST(_bars([1.0] * 20))
    assert sie.observe_bar(c, st, "0xa", "T", "C", None, 1.0, "0xaaa") is None
    assert sie.observe_bar(c, st, "0xa", "T", "C", _Pos(), 1.0, "") is None


def test_nan_and_garbage_bars_fail_open():
    sie.reset()
    _tmp_path()
    c = _cfg()
    st = _ST([[1, "x", None, 2, "x", "y"]] * 3)
    sie._ds_fetch = lambda full: None
    sie._DS_LAST["ts"] = 0.0
    r = sie.observe_bar(c, st, "0xa", "T", "C", _Pos(price=1.0), 1.0,
                        "0xaaa", bar_ts=None)
    assert r is not None and r["rsi14"] is None and r["bar_ts"] is None
