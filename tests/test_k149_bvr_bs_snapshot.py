# -*- coding: utf-8 -*-
"""K149 (07/11) — BVR rows + snapshot buy/sell DexScreener (log-only, NOL gate).

K144 mencatat kandidat BUY B yang di-blok B-quality, tapi TANPA data
buy/sell → counterfactual tak bisa dibedakan (masih buy-dominated vs sudah
sell-dominated). K149 menambahkan fetch txns DS INLINE di observe_blocked:
bs_m5/m15/h1 + buys/sells_h1 + liq_usd + ds_ok/ds_src. Flag
shadow_bvr_bs_enabled (default True), pacing >=3s, fail-open.

Kontrak yang diuji:
1. flag default ON (shadow_bvr_bs_enabled=True)
2. full_addr + flag ON → row berisi bs_* dari fetcher (mock, tanpa network)
3. flag OFF → ds_src="disabled", ds_ok=False, bs_* None
4. full_addr kosong → ds_src="no_addr", NOL call fetcher
5. pacing: call kedua <3s → ds_src="pacing", fetcher tak dipanggil
6. fetcher raise → ds_src="error", row tetap ditulis (fail-open)
7. NOL efek ke keputusan: engine pass full_addr, observe_blocked tak menimpa ev
"""
import sys
import time
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime.config import RegimeConfig  # noqa: E402
from regime import shadow_bvr_blocked as svb  # noqa: E402


class _Cfg:
    def __init__(self, bs=True, bvr=True):
        self.shadow_bvr_blocked_enabled = bvr
        self.shadow_bvr_bs_enabled = bs


class _St:
    def __init__(self):
        self.bars_4h = [[0, 1, 2, 1, 1.5, 100.0]] * 10
        self.mcap_usd = 12_345.0


_DS_MOCK = {"bs_m5": 2.5, "bs_m15": 1.8, "bs_h1": 1.2,
            "buys_h1": 24.0, "sells_h1": 20.0, "liq_usd": 45_000.0}


def _mock_fetch(monkeypatch, result=None, raise_exc=False):
    calls = {"n": 0}

    def _fn(addr, with_vol=False):  # [K153] fetcher kini terima with_vol kwarg
        calls["n"] += 1
        calls["last_addr"] = addr
        if raise_exc:
            raise RuntimeError("network down")
        return result if result is not None else dict(_DS_MOCK)

    monkeypatch.setattr(svb, "_ds_fetch", _fn)
    return calls


def _reset_all(monkeypatch, tmp_path):
    monkeypatch.setattr(svb, "PATH", tmp_path / "bvr149.jsonl")
    monkeypatch.setattr(svb, "_DS_LAST", {"ts": 0.0})
    svb.reset()


def test_k149_flag_default_on():
    c = RegimeConfig()
    assert getattr(c, "shadow_bvr_bs_enabled", False) is True


def test_k149_row_with_ds_snapshot(tmp_path, monkeypatch):
    _reset_all(monkeypatch, tmp_path)
    calls = _mock_fetch(monkeypatch)
    row = svb.observe_blocked(_Cfg(True), _St(), "0xaaa", "TA", 0.72,
                              msg="SKIP entry: B quality — vol_ratio 0.72 < 1.0",
                              ev_price=0.001, ts=1_793_000_000.0,
                              full_addr="0xaaa_full_addr")
    assert row is not None and calls["n"] == 1
    assert calls["last_addr"] == "0xaaa_full_addr"
    assert row["ds_ok"] is True and row["ds_src"] == "ok"
    assert row["bs_m5"] == 2.5 and row["bs_h1"] == 1.2
    assert row["buys_h1"] == 24.0 and row["sells_h1"] == 20.0
    assert row["liq_usd"] == 45_000.0
    # field lama K144 tetap utuh
    assert row["vr"] == 0.72 and row["n_bars"] == 10


def test_k149_flag_off_disabled_no_fetch(tmp_path, monkeypatch):
    _reset_all(monkeypatch, tmp_path)
    calls = _mock_fetch(monkeypatch)
    row = svb.observe_blocked(_Cfg(bs=False), _St(), "0xbbb", "TB", 0.5,
                              ts=1_793_000_000.0, full_addr="0xbbb_full")
    assert row is not None and calls["n"] == 0
    assert row["ds_ok"] is False and row["ds_src"] == "disabled"
    assert row["bs_m5"] is None and row["bs_h1"] is None


def test_k149_no_addr_no_fetch(tmp_path, monkeypatch):
    _reset_all(monkeypatch, tmp_path)
    calls = _mock_fetch(monkeypatch)
    row = svb.observe_blocked(_Cfg(True), _St(), "0xccc", "TC", 0.9,
                              ts=1_793_000_000.0, full_addr=None)
    assert row is not None and calls["n"] == 0
    assert row["ds_ok"] is False and row["ds_src"] == "no_addr"


def test_k149_pacing_blocks_second_call(tmp_path, monkeypatch):
    _reset_all(monkeypatch, tmp_path)
    calls = _mock_fetch(monkeypatch)
    t0 = 1_793_000_000.0
    r1 = svb.observe_blocked(_Cfg(True), _St(), "0x111", "T1", 0.7,
                             ts=t0, full_addr="0x111_full")
    assert r1["ds_src"] == "ok"
    r2 = svb.observe_blocked(_Cfg(True), _St(), "0x222", "T2", 0.7,
                             ts=t0 + 600, full_addr="0x222_full")
    # token beda → lolos dedupe baris, tapi fetch ke-2 <3s → pacing
    assert r2 is not None and r2["ds_src"] == "pacing" and r2["ds_ok"] is False
    assert calls["n"] == 1


def test_k149_fetcher_raise_fail_open(tmp_path, monkeypatch):
    _reset_all(monkeypatch, tmp_path)
    _mock_fetch(monkeypatch, raise_exc=True)
    row = svb.observe_blocked(_Cfg(True), _St(), "0xddd", "TD", 0.6,
                              ts=1_793_000_000.0, full_addr="0xddd_full")
    assert row is not None  # row tetap ditulis
    assert row["ds_ok"] is False and row["ds_src"] == "error"
    assert row["vr"] == 0.6  # data inti K144 tak terpengaruh


def test_k149_engine_passes_full_addr_no_ev_overwrite():
    # kontrak log-only: engine pass full_addr + tidak menimpa ev di blok BVR
    src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
    seg = src[src.index("from .shadow_bvr_blocked"):src.index("# K11(ii)")]
    assert "full_addr=token" in seg
    assert "ds_src" not in seg  # ds logic hidup di modul shadow, bukan engine
