# -*- coding: utf-8 -*-
"""K153 (07/11) — SNAPSHOT VOLUME USD + priceChange di row shadow (log-only, NOL gate).

Kasus VOLT 07/11: tx-count DS buy-dominated (h1 23:3, h24 243:26) tapi harga -4%
→ distribusi whale (sell USD besar, buy tx kecil banyak) tak terbaca dari
tx-count. K153: _fetch_ds_txns(with_vol=True) juga parse volume.{m5,m15,h1}
(USD) + priceChange dari RESPONS SAMA (nol call tambahan); field vol_*/chg_*
masuk row shadow_bs_entry (sweep) & shadow_bvr_blocked (observe_blocked) bila
config.shadow_vol_snapshot_enabled=True.

Kontrak yang diuji:
1. flag default ON (shadow_vol_snapshot_enabled=True)
2. _fetch_ds_txns with_vol=True → vol_*/chg_* ter-parse benar dari respons sama
3. _fetch_ds_txns with_vol=False → TANPA key vol_*/chg_* (bentuk K149 utuh)
4. respons tanpa volume/priceChange + with_vol=True → vol_* None, tak crash
5. sweep: flag ON → with_vol diteruskan + row bawa vol_*; flag OFF → row bentuk K149
6. observe_blocked: flag ON → row bawa vol_*; flag OFF → row bentuk K149
7. log-only: NOL efek keputusan (kontrak K149 engine tetap terpenuhi)
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime.config import RegimeConfig  # noqa: E402
from regime import shadow_bs_fetch as sb  # noqa: E402
from regime import shadow_bvr_blocked as svb  # noqa: E402

_DS_JSON = json.dumps({
    "pairs": [{
        "liquidity": {"usd": 45_000.0},
        "txns": {"m5": {"buys": 7, "sells": 0}, "m15": {"buys": 12, "sells": 5},
                 "h1": {"buys": 23, "sells": 3}},
        "volume": {"m5": 1_234.5, "m15": 5_678.9, "h1": 45_000.25},
        "priceChange": {"m5": 0.11, "m15": -1.2, "h1": -3.79},
    }]
})


class _FakeResp:
    def read(self):
        return _DS_JSON.encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _patch_urlopen(monkeypatch):
    calls = {"n": 0}

    def _fake_urlopen(req, timeout=None):
        calls["n"] += 1
        return _FakeResp()

    monkeypatch.setattr(sb.urllib.request, "urlopen", _fake_urlopen)
    return calls


class _Cfg:
    def __init__(self, vol=True, bs=True, bvr=True):
        self.shadow_bvr_blocked_enabled = bvr
        self.shadow_bvr_bs_enabled = bs
        self.shadow_vol_snapshot_enabled = vol
        self.shadow_bs_entry_enabled = True  # utk jalur sweep()


def _cfg_for_sweep(vol: bool) -> object:
    """Cfg khusus sweep: shadow_bs_entry_enabled + shadow_vol_snapshot_enabled."""
    return _Cfg(vol=vol)


class _St:
    def __init__(self):
        self.bars_4h = [[0, 1, 2, 1, 1.5, 100.0]] * 10
        self.mcap_usd = 12_345.0


def test_k153_flag_default_on():
    c = RegimeConfig()
    assert getattr(c, "shadow_vol_snapshot_enabled", False) is True


def test_k153_fetch_parses_vol_same_response(monkeypatch):
    calls = _patch_urlopen(monkeypatch)
    out = sb._fetch_ds_txns("0xabc", with_vol=True)
    assert calls["n"] == 1  # NOL call tambahan
    assert out["vol_m5"] == 1_234.5 and out["vol_h1"] == 45_000.25
    assert out["chg_m5"] == 0.11 and out["chg_h1"] == -3.79
    # field lama tetap benar
    assert out["bs_m5"] is None  # sells=0 → tak terdefinisi
    assert out["bs_h1"] == round(23 / 3, 2)
    assert out["buys_h1"] == 23.0 and out["sells_h1"] == 3.0
    assert out["liq_usd"] == 45_000.0


def test_k153_fetch_no_vol_keys_when_disabled(monkeypatch):
    _patch_urlopen(monkeypatch)
    out = sb._fetch_ds_txns("0xabc", with_vol=False)
    assert not any(k.startswith(("vol_", "chg_")) for k in out), "bentuk K149: tanpa vol_/chg_"
    assert out["bs_h1"] == round(23 / 3, 2)  # inti K140 utuh


def test_k153_fetch_missing_vol_graceful(monkeypatch):
    # respons lama tanpa volume/priceChange → vol_* None, TIDAK crash (fail-open)
    monkeypatch.setattr(sb, "_DS_JSON", None, raising=False)  # noop guard
    global _DS_JSON
    old = _DS_JSON
    try:
        globals()["_DS_JSON"] = json.dumps({
            "pairs": [{"liquidity": {"usd": 1.0},
                       "txns": {"h1": {"buys": 1, "sells": 1}}}],
        })
        _patch_urlopen(monkeypatch)
        out = sb._fetch_ds_txns("0xabc", with_vol=True)
        assert out is not None and out["vol_h1"] is None and out["chg_h1"] is None
    finally:
        globals()["_DS_JSON"] = old


def _setup_sweep(monkeypatch, tmp_path):
    sb.reset()
    monkeypatch.setattr(sb, "PATH", tmp_path / "bs_entry153.jsonl")
    monkeypatch.setattr(sb, "EB_DIR", tmp_path / "eb")
    sb.EB_DIR.mkdir(exist_ok=True)
    now = time.time()
    (sb.EB_DIR / f"0x{'a'*40}_{int(now-120)}.json").write_text(
        json.dumps({"ts": now - 120, "token": "0x" + "a" * 40, "symbol": "A",
                    "regime": "B_MOMENTUM", "entry_px": 1.0, "entry_usd": 100.0,
                    "bars_4h": []}), encoding="utf-8")
    fetch_calls = {"kwargs": [], "n": 0}

    def _fake_fetch(addr, with_vol=False):
        fetch_calls["n"] += 1
        fetch_calls["kwargs"].append({"addr": addr, "with_vol": with_vol})
        return {"bs_h1": 7.67, "buys_h1": 23.0, "sells_h1": 3.0, "liq_usd": 45_000.0,
                "vol_h1": 45_000.25, "chg_h1": -3.79}

    monkeypatch.setattr(sb, "_fetch_ds_txns", _fake_fetch)
    monkeypatch.setattr(sb, "_full_addr_of", lambda t16: "0x" + "a" * 40)
    return fetch_calls


def test_k153_sweep_row_has_vol_when_flag_on(tmp_path, monkeypatch):
    calls = _setup_sweep(monkeypatch, tmp_path)
    row = sb.sweep(_Cfg(vol=True), now=time.time())
    assert row is not None and calls["n"] == 1
    assert calls["kwargs"][0]["with_vol"] is True
    assert row["vol_h1"] == 45_000.25 and row["chg_h1"] == -3.79
    assert row["ds_ok"] is True


def test_k153_sweep_row_k149_shape_when_flag_off(tmp_path, monkeypatch):
    calls = _setup_sweep(monkeypatch, tmp_path)
    row = sb.sweep(_Cfg(vol=False), now=time.time())
    assert row is not None and calls["n"] == 1
    assert calls["kwargs"][0]["with_vol"] is False
    assert not any(k.startswith(("vol_", "chg_")) for k in row), "flag off = bentuk K149"
    assert row["bs_h1"] == 7.67  # inti K140 tetap


def _reset_bvr(monkeypatch, tmp_path):
    monkeypatch.setattr(svb, "PATH", tmp_path / "bvr153.jsonl")
    monkeypatch.setattr(svb, "_DS_LAST", {"ts": 0.0})
    svb.reset()


def test_k153_bvr_row_has_vol_when_flag_on(tmp_path, monkeypatch):
    _reset_bvr(monkeypatch, tmp_path)
    fetch_calls = {"n": 0}

    def _fake_fetch(addr, with_vol=False):
        fetch_calls["n"] += 1
        fetch_calls["with_vol"] = with_vol
        return {"bs_h1": 1.2, "vol_h1": 9_000.0, "chg_h1": -2.5}

    monkeypatch.setattr(svb, "_ds_fetch", _fake_fetch)
    row = svb.observe_blocked(_Cfg(vol=True), _St(), "0xaaa", "TA", 0.72,
                              ts=1_793_000_000.0, full_addr="0xaaa_full")
    assert row is not None and fetch_calls["n"] == 1
    assert fetch_calls["with_vol"] is True
    assert row["vol_h1"] == 9_000.0 and row["chg_h1"] == -2.5
    assert row["ds_ok"] is True and row["ds_src"] == "ok"


def test_k153_bvr_row_k149_shape_when_flag_off(tmp_path, monkeypatch):
    _reset_bvr(monkeypatch, tmp_path)
    fetch_calls = {"n": 0}

    def _fake_fetch(addr, with_vol=False):
        fetch_calls["n"] += 1
        fetch_calls["with_vol"] = with_vol
        return {"bs_h1": 1.2}

    monkeypatch.setattr(svb, "_ds_fetch", _fake_fetch)
    row = svb.observe_blocked(_Cfg(vol=False), _St(), "0xbbb", "TB", 0.5,
                              ts=1_793_000_000.0, full_addr="0xbbb_full")
    assert row is not None and fetch_calls["with_vol"] is False
    assert not any(k.startswith(("vol_", "chg_")) for k in row), "flag off = bentuk K149"
    assert row["vr"] == 0.5  # inti K144 tetap


def test_k153_log_only_contract_unchanged():
    # kontrak K149 tetap: engine pass full_addr, ds logic tetap di modul shadow
    src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
    seg = src[src.index("from .shadow_bvr_blocked"):src.index("# K11(ii)")]
    assert "full_addr=token" in seg
    assert "ds_src" not in seg
    assert "shadow_vol_snapshot_enabled" not in seg  # flag tak disentuh engine
