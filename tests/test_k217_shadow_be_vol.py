# -*- coding: utf-8 -*-
"""K217 (01/12): shadow BE-VOL — cross-check volume Birdeye vs bar engine.

LOG-ONLY. Yang dikunci (tanpa jaringan, monkeypatch, pola test_k216):
- observe_buy tak pernah raise (fail-open), row selalu ditulis ke PATH sandbox
- flag off → row tak ditulis (rollback 1 flag)
- dedupe per (token16, jam) → BUY ulang di cycle berikut tak menulis dobel
- Birdeye sukses → be_v24h_usd + be_ratio terisi dari data fetch (difake)
- Birdeye gagal/kuota → row tetap ditulis, be_* = None, reason=cooldown_or_fail
- tanpa key → row ditulis dgn reason=no_key (coverage jujur), tanpa fetch
- bars_vol24 None bila <6 bar (fail-honest), vr None bila <9 bar (rumus K137)
- be_ratio None saat bars_vol24 = 0 (tak pernah ZeroDivisionError)
"""
import json
import sys
import time

import pytest
from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from regime import shadow_be_vol as sb  # noqa: E402
from regime.config import RegimeConfig  # noqa: E402


def _bars(vols):
    """Bar gaya engine: [ts, o, h, l, c, vol]."""
    base = time.time() - 4 * 3600 * len(vols)
    return [[base + i * 4 * 3600, 1.0, 1.1, 0.9, 1.0, v]
            for i, v in enumerate(vols)]


@pytest.fixture()
def sandbox(tmp_path, monkeypatch):
    p = tmp_path / "sbev.jsonl"
    monkeypatch.setattr(sb, "PATH", p)
    monkeypatch.setattr(sb, "ENV_PATH", tmp_path / "no.env")  # tanpa key
    sb._STATE["be_fail_ts"] = 0.0
    sb.SEEN.clear()
    return p


def test_flag_off_no_row(sandbox):
    cfg = replace(RegimeConfig(), shadow_be_vol_enabled=False)
    st = SimpleNamespace(bars_4h=_bars([1.0] * 12))
    r = sb.observe_buy(cfg, st, "tok123", "SYM", token_full="aaa",
                       regime="C_POSTPUMP", ev_price=0.001)
    assert r is None and not sandbox.exists()


def test_row_written_and_fail_open_no_key(sandbox):
    cfg = RegimeConfig()
    st = SimpleNamespace(bars_4h=_bars([100.0] * 12), mcap_usd=250_000)
    r = sb.observe_buy(cfg, st, "tok123", "SYM", token_full="aaa",
                       regime="A_EARLY", ev_price=0.002)
    assert r is not None
    row = json.loads(sandbox.read_text(encoding="utf-8").strip().split("\n")[0])
    assert row["event"] == "be_vol"
    assert row["token16"] == "tok123"
    assert row["be_v24h_usd"] is None        # tanpa key → tak ada data BE
    assert row["reason"] == "no_key"
    assert row["bars_vol24"] == 600.0        # 6 bar × 100
    assert row["vr"] == 1.0                  # vol seragam → vr = 1.0
    assert row["be_ratio"] is None           # salah satu sisi kosong


def test_be_success_ratio(sandbox, monkeypatch):
    cfg = RegimeConfig()
    st = SimpleNamespace(bars_4h=_bars([100.0] * 6 + [300.0] * 6))
    monkeypatch.setattr(sb, "_be_fetch", lambda a: {
        "v24hUSD": 1200.0, "holder": 555})
    r = sb.observe_buy(cfg, st, "tok9", "UP", token_full="bbb",
                       regime="C_POSTPUMP", ev_price=0.005)
    assert r["be_v24h_usd"] == 1200.0
    assert r["be_holder"] == 555.0
    assert r["be_ratio"] == 0.67              # 1200 / (300×6) = 0.67 (bar sedang naik)
    assert r["reason"] is None
    assert r["be_keys"] is not None


def test_be_fail_cooldown_row_honest(sandbox, monkeypatch):
    cfg = RegimeConfig()
    st = SimpleNamespace(bars_4h=_bars([50.0] * 12))
    monkeypatch.setattr(sb, "_be_fetch", lambda a: None)
    sb._STATE["be_fail_ts"] = time.time()    # cooldown aktif
    r = sb.observe_buy(cfg, st, "tok7", "DN", token_full="ccc",
                       regime="B_MOMENTUM", ev_price=0.001)
    assert r["be_v24h_usd"] is None
    assert r["reason"] == "cooldown_or_fail"


def test_dedupe_per_hour(sandbox):
    cfg = RegimeConfig()
    st = SimpleNamespace(bars_4h=_bars([10.0] * 12))
    sb.observe_buy(cfg, st, "tokD", "DD", token_full="d1", regime="A_EARLY")
    sb.observe_buy(cfg, st, "tokD", "DD", token_full="d1", regime="A_EARLY")
    lines = sandbox.read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 1


def test_short_bars_honest_none(sandbox):
    cfg = RegimeConfig()
    st = SimpleNamespace(bars_4h=_bars([1.0] * 4))
    r = sb.observe_buy(cfg, st, "tokS", "SS", token_full="s1",
                       regime="A_EARLY")
    assert r["bars_vol24"] is None           # <6 bar → None (fail-honest)
    assert r["vr"] is None                   # <9 bar → None
    assert r["n_bars"] == 4


def test_zero_vol_never_divides(sandbox, monkeypatch):
    cfg = RegimeConfig()
    st = SimpleNamespace(bars_4h=_bars([0.0] * 12))
    monkeypatch.setattr(sb, "_be_fetch", lambda a: {"v24hUSD": 500.0})
    r = sb.observe_buy(cfg, st, "tokZ", "ZZ", token_full="z1", regime="A_EARLY")
    assert r["be_ratio"] is None             # bars_vol24 = 0 → tak membagi


def test_no_addr_row_with_reason(sandbox):
    cfg = RegimeConfig()
    st = SimpleNamespace(bars_4h=_bars([5.0] * 12))
    r = sb.observe_buy(cfg, st, "tokN", "NN", token_full="",
                       regime="A_EARLY")
    assert r["reason"] == "no_addr"
    assert r["be_v24h_usd"] is None
