# -*- coding: utf-8 -*-
"""K151 (07/11) — MKT/CDIST blocked rows + snapshot buy/sell DexScreener.

Ekstensi pola K149 ke dua shadow lane lain:
- shadow_mkt_blocked (K148): kandidat BUY di-blok market-dump gate K11(ii)
- shadow_cdist_blocked (K145): kandidat BUY C di-blok gate distribusi bab 13

Keduanya kini fetch txns DS INLINE saat blokir (bs_m5/m15/h1 + buys/sells_h1
+ liq_usd + ds_ok/ds_src) supaya counterfactual bisa dibedakan: terblok tapi
masih buy-dominated = gate buang peluang; sell-dominated = gate benar.
Pacing >=3s per modul, fail-open, 1 flag rollback per modul.

Kontrak yang diuji (per modul):
1. flag default ON
2. full_addr + flag ON → row berisi bs_* (mock fetcher, tanpa network)
3. flag OFF → ds_src="disabled", ds_ok=False, fetcher tak dipanggil
4. full_addr kosong → ds_src="no_addr", NOL call
5. pacing: call kedua <3s → ds_src="pacing"
6. fetcher raise → ds_src="error", row tetap ditulis (fail-open)
7. field lama lane tetap utuh (K148/K145/K150 bar_ts guard tak tersentuh)
"""
import sys
import time
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime.config import RegimeConfig  # noqa: E402
from regime import shadow_mkt_blocked as smb  # noqa: E402
from regime import shadow_cdist_blocked as scb  # noqa: E402


class _St:
    def __init__(self):
        self.bars_4h = [[0, 1, 2, 1, 1.5, 100.0]] * 10
        self.mcap_usd = 27_000.0


_DS_MOCK = {"bs_m5": 2.5, "bs_m15": 1.8, "bs_h1": 1.2,
            "buys_h1": 24.0, "sells_h1": 20.0, "liq_usd": 45_000.0}


def _mock_fetch(mod, monkeypatch, raise_exc=False):
    calls = {"n": 0}

    def _fn(addr):
        calls["n"] += 1
        calls["last_addr"] = addr
        if raise_exc:
            raise RuntimeError("network down")
        return dict(_DS_MOCK)

    monkeypatch.setattr(mod, "_ds_fetch", _fn)
    return calls


def _reset(mod, monkeypatch, tmp_path, name):
    monkeypatch.setattr(mod, "PATH", tmp_path / name)
    monkeypatch.setattr(mod, "_DS_LAST", {"ts": 0.0})
    mod.reset()


# ============ shadow_mkt_blocked (K148 lane) ============

def test_k151_mkt_flag_default_on():
    c = RegimeConfig()
    assert getattr(c, "shadow_mkt_bs_enabled", False) is True


def test_k151_mkt_row_with_ds(tmp_path, monkeypatch):
    _reset(smb, monkeypatch, tmp_path, "mkt151.jsonl")
    calls = _mock_fetch(smb, monkeypatch)
    row = smb.observe_blocked(_St() and type("C", (), {
        "shadow_mkt_blocked_enabled": True,
        "shadow_mkt_bs_enabled": True})(),
        _St(), "0xmkt", "MK", -4.2, -3.0, msg="SKIP: market dump",
        ev_price=0.001, ts=1_793_000_000.0, full_addr="0xmkt_full")
    assert row is not None and calls["n"] == 1
    assert calls["last_addr"] == "0xmkt_full"
    assert row["ds_ok"] is True and row["ds_src"] == "ok"
    assert row["bs_h1"] == 1.2 and row["buys_h1"] == 24.0
    # field K148 tetap utuh
    assert row["mcap_24h_pct"] == -4.2 and row["dump_pct"] == -3.0


def test_k151_mkt_flag_off(tmp_path, monkeypatch):
    _reset(smb, monkeypatch, tmp_path, "mkt151b.jsonl")
    calls = _mock_fetch(smb, monkeypatch)
    row = smb.observe_blocked(type("C", (), {
        "shadow_mkt_blocked_enabled": True,
        "shadow_mkt_bs_enabled": False})(),
        _St(), "0xmkt2", "M2", -4.0, -3.0,
        ts=1_793_000_000.0, full_addr="0xmkt2_full")
    assert row is not None and calls["n"] == 0
    assert row["ds_ok"] is False and row["ds_src"] == "disabled"


def test_k151_mkt_no_addr(tmp_path, monkeypatch):
    _reset(smb, monkeypatch, tmp_path, "mkt151c.jsonl")
    calls = _mock_fetch(smb, monkeypatch)
    row = smb.observe_blocked(type("C", (), {
        "shadow_mkt_blocked_enabled": True,
        "shadow_mkt_bs_enabled": True})(),
        _St(), "0xmkt3", "M3", -4.0, -3.0,
        ts=1_793_000_000.0, full_addr=None)
    assert row is not None and calls["n"] == 0
    assert row["ds_ok"] is False and row["ds_src"] == "no_addr"


def test_k151_mkt_pacing(tmp_path, monkeypatch):
    _reset(smb, monkeypatch, tmp_path, "mkt151d.jsonl")
    calls = _mock_fetch(smb, monkeypatch)
    cfg = type("C", (), {"shadow_mkt_blocked_enabled": True,
                         "shadow_mkt_bs_enabled": True})()
    r1 = smb.observe_blocked(cfg, _St(), "0xp1", "P1", -4.0, -3.0,
                             ts=1_793_000_000.0, full_addr="0xp1_full")
    r2 = smb.observe_blocked(cfg, _St(), "0xp2", "P2", -4.0, -3.0,
                             ts=1_793_000_600.0, full_addr="0xp2_full")
    assert r1["ds_src"] == "ok"
    assert r2 is not None and r2["ds_src"] == "pacing" and r2["ds_ok"] is False
    assert calls["n"] == 1


def test_k151_mkt_fetcher_raise_fail_open(tmp_path, monkeypatch):
    _reset(smb, monkeypatch, tmp_path, "mkt151e.jsonl")
    _mock_fetch(smb, monkeypatch, raise_exc=True)
    row = smb.observe_blocked(type("C", (), {
        "shadow_mkt_blocked_enabled": True,
        "shadow_mkt_bs_enabled": True})(),
        _St(), "0xmkt4", "M4", -4.0, -3.0,
        ts=1_793_000_000.0, full_addr="0xmkt4_full")
    assert row is not None
    assert row["ds_ok"] is False and row["ds_src"] == "error"
    assert row["mcap_24h_pct"] == -4.0  # data inti K148 tak terpengaruh


def test_k151_engine_passes_full_addr_to_mkt():
    src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
    seg = src[src.index("from .shadow_mkt_blocked"):src.index("# K11(i)")]
    assert "full_addr=token" in seg


# ============ shadow_cdist_blocked (K145 lane) ============

def test_k151_cdist_flag_default_on():
    c = RegimeConfig()
    assert getattr(c, "shadow_cdist_bs_enabled", False) is True


def test_k151_cdist_row_with_ds(tmp_path, monkeypatch):
    _reset(scb, monkeypatch, tmp_path, "cdist151.jsonl")
    calls = _mock_fetch(scb, monkeypatch)
    row = scb.observe_blocked(type("C", (), {
        "shadow_cdist_blocked_enabled": True,
        "shadow_cdist_bs_enabled": True})(),
        "0xcdist", "CD", lower_high_count=2, retrace_pct=8.5, absorb_bars=1,
        px=0.00042, mcap_usd=45_000.0, ts=1_793_000_000.0,
        bar_ts=1_792_998_400.0, full_addr="0xcdist_full")
    assert row is not None and calls["n"] == 1
    assert calls["last_addr"] == "0xcdist_full"
    assert row["ds_ok"] is True and row["ds_src"] == "ok"
    assert row["bs_m15"] == 1.8 and row["sells_h1"] == 20.0
    # field K145/K150 tetap utuh
    assert row["lower_high_count"] == 2 and row["px"] == 0.00042
    assert row["bar_ts"] == 1_792_998_400.0


def test_k151_cdist_flag_off(tmp_path, monkeypatch):
    _reset(scb, monkeypatch, tmp_path, "cdist151b.jsonl")
    calls = _mock_fetch(scb, monkeypatch)
    row = scb.observe_blocked(type("C", (), {
        "shadow_cdist_blocked_enabled": True,
        "shadow_cdist_bs_enabled": False})(),
        "0xcdist2", "C2", lower_high_count=2,
        ts=1_793_000_000.0, bar_ts=1_792_998_400.0,
        full_addr="0xcdist2_full")
    assert row is not None and calls["n"] == 0
    assert row["ds_ok"] is False and row["ds_src"] == "disabled"


def test_k151_cdist_no_addr(tmp_path, monkeypatch):
    _reset(scb, monkeypatch, tmp_path, "cdist151c.jsonl")
    calls = _mock_fetch(scb, monkeypatch)
    row = scb.observe_blocked(type("C", (), {
        "shadow_cdist_blocked_enabled": True,
        "shadow_cdist_bs_enabled": True})(),
        "0xcdist3", "C3", lower_high_count=2,
        ts=1_793_000_000.0, full_addr=None)
    assert row is not None and calls["n"] == 0
    assert row["ds_ok"] is False and row["ds_src"] == "no_addr"


def test_k151_cdist_pacing(tmp_path, monkeypatch):
    _reset(scb, monkeypatch, tmp_path, "cdist151d.jsonl")
    calls = _mock_fetch(scb, monkeypatch)
    cfg = type("C", (), {"shadow_cdist_blocked_enabled": True,
                         "shadow_cdist_bs_enabled": True})()
    r1 = scb.observe_blocked(cfg, "0xq1", "Q1", lower_high_count=2,
                             ts=1_793_000_000.0, full_addr="0xq1_full")
    r2 = scb.observe_blocked(cfg, "0xq2", "Q2", lower_high_count=2,
                             ts=1_793_000_600.0, full_addr="0xq2_full")
    assert r1["ds_src"] == "ok"
    assert r2 is not None and r2["ds_src"] == "pacing" and r2["ds_ok"] is False
    assert calls["n"] == 1


def test_k151_cdist_fetcher_raise_fail_open(tmp_path, monkeypatch):
    _reset(scb, monkeypatch, tmp_path, "cdist151e.jsonl")
    _mock_fetch(scb, monkeypatch, raise_exc=True)
    row = scb.observe_blocked(type("C", (), {
        "shadow_cdist_blocked_enabled": True,
        "shadow_cdist_bs_enabled": True})(),
        "0xcdist4", "C4", lower_high_count=3, px=0.001,
        ts=1_793_000_000.0, full_addr="0xcdist4_full")
    assert row is not None
    assert row["ds_ok"] is False and row["ds_src"] == "error"
    assert row["lower_high_count"] == 3  # data inti K145 tak terpengaruh


def test_k151_strategy_passes_full_addr_to_cdist():
    src = (ROOT / "src" / "regime" / "strategies_v2.py").read_text(encoding="utf-8")
    assert "full_addr=self.token" in src
