# -*- coding: utf-8 -*-
"""Test K157 — shadow bcflip + kolom mcap_24h_pct entry_ctx (deterministik, tanpa network)."""
from __future__ import annotations

import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from regime import shadow_bcflip
from regime.engine import _ENTRY_CTX_KEYS, entry_ctx_snapshot


class _Cfg:
    shadow_bcflip_enabled = True


class _St:
    mcap_usd = 5_000_000.0
    liquidity_usd = 250_000.0


def test_observe_flip_writes_row(tmp_path, monkeypatch):
    monkeypatch.setattr(shadow_bcflip, "PATH", tmp_path / "bcflip.jsonl")
    shadow_bcflip.SEEN.clear()
    row = shadow_bcflip.observe_flip(
        _Cfg(), _St(), "0xabc12345", "TST", "B_MOMENTUM", "B-dump",
        -3.5, -3.0, ev_price=0.001, vr=1.4, msg="uji")
    assert row is not None
    lines = [json.loads(l) for l in open(shadow_bcflip.PATH, encoding="utf-8") if l.strip()]
    assert len(lines) == 1
    r = lines[0]
    assert r["side"] == "B-dump" and r["mcap_24h_pct"] == -3.5 and r["dump_pct"] == -3.0
    assert r["token16"] == "0xabc12345" and r["mcap_usd"] == 5_000_000.0


def test_observe_flip_dedupe_per_hour(tmp_path, monkeypatch):
    monkeypatch.setattr(shadow_bcflip, "PATH", tmp_path / "bcflip.jsonl")
    shadow_bcflip.SEEN.clear()
    a = shadow_bcflip.observe_flip(_Cfg(), _St(), "0xabc", "T", "B_MOMENTUM", "B-dump", -3.2, -3.0, ts=1000.0)
    b = shadow_bcflip.observe_flip(_Cfg(), _St(), "0xabc", "T", "B_MOMENTUM", "B-dump", -3.2, -3.0, ts=1100.0)
    c = shadow_bcflip.observe_flip(_Cfg(), _St(), "0xabc", "T", "B_MOMENTUM", "B-dump", -3.2, -3.0, ts=4500.0)  # jam beda
    assert a is not None and b is None and c is not None


def test_observe_flip_disabled_noop(tmp_path, monkeypatch):
    monkeypatch.setattr(shadow_bcflip, "PATH", tmp_path / "bcflip.jsonl")
    shadow_bcflip.SEEN.clear()

    class Off(_Cfg):
        shadow_bcflip_enabled = False

    row = shadow_bcflip.observe_flip(Off(), _St(), "0xabc", "T", "C_POSTPUMP", "C-ok", -1.0, -3.0)
    assert row is None
    assert not (tmp_path / "bcflip.jsonl").exists()


def test_observe_flip_failopen_no_raise(tmp_path, monkeypatch):
    monkeypatch.setattr(shadow_bcflip, "PATH", tmp_path / "bcflip.jsonl")
    shadow_bcflip.SEEN.clear()
    # st rusak (tanpa attr) → tetap tidak raise, row tetap ditulis dgn None
    class Broken:
        pass

    row = shadow_bcflip.observe_flip(_Cfg(), Broken(), "0xabc", "T", "B_MOMENTUM", "B-dump", None, -3.0)
    assert row is not None


def test_entry_ctx_snapshot_includes_mcap_24h_pct():
    snap = entry_ctx_snapshot({"mcap_24h_pct": -3.42, "vol_ratio": 1.4})
    assert snap.get("mcap_24h_pct") == -3.42
    # kolom terdaftar di _ENTRY_CTX_KEYS (dibawa ke entry_ctx jurnal)
    assert "mcap_24h_pct" in _ENTRY_CTX_KEYS
