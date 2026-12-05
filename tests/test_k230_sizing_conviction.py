# -*- coding: utf-8 -*-
"""Test K230: sizing conviction shadow (log-only, file ketiga, nol efek engine).

Prereg: docs/preregister_k230_sizing_conviction_0412.md
- multiplier beku: stage-B (bs>=1.3 & vr>=1.5) → 1.5; whale_net_sell → 0.5
  (menang bila bentrok); selain itu 1.0
- size_ref: tier_usd dari sizing_tier(mcap), would_size = tier × mult
- pair: join fwd_ret → baseline$/delta$; size_ref terpakai SEKALI (paired_ts)
- flag: SIZING_CONVICTION_SHADOW=0 → nol tulis
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, r"D:\bots\trenches-solana\src")

from regime import seller_exhaustion_gt as seg
from regime import config as cfgmod


def _setup(tmpdir: Path):
    seg.GT_FLOW_PATH = tmpdir / "k208_gt_flow.json"
    seg.GT_JSONL = tmpdir / "gt.jsonl"
    seg.CONV_JSONL = tmpdir / "conv.jsonl"
    seg._GT_FLOW.clear()
    return seg.CONV_JSONL


def _conv_rows(path: Path, event=None):
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(line)
        except Exception:
            continue
        if event is None or d.get("event") == event:
            out.append(d)
    return out


def test_k230_multiplier_frozen():
    # angka beku prereg — bukan hasil data
    assert seg.CONV_STAGE_B_BS == 1.3 and seg.CONV_STAGE_B_VR == 1.5
    assert seg.CONV_UP == 1.5 and seg.CONV_DOWN == 0.5
    # stage-B → 1.5
    assert seg._conv_multiplier(1.4, 1.6, False) == 1.5
    # whale menang bila bentrok (defensif) → 0.5
    assert seg._conv_multiplier(2.0, 3.0, True) == 0.5
    # netral
    assert seg._conv_multiplier(1.0, 1.0, False) == 1.0
    assert seg._conv_multiplier(1.4, None, False) == 1.0   # vr kosong
    assert seg._conv_multiplier(None, 2.0, False) == 1.0   # bs kosong


def test_k230_size_ref_and_pair(tmp_path=None):
    tmpdir = Path(tempfile.mkdtemp())
    conv = _setup(tmpdir)
    now = time.time()
    cfg = cfgmod.RegimeConfig()

    # flow: bs_1h 1.4 (>=1.3) → stage-B jika vol_ratio >= 1.5; sell dipecah
    # ke wallet kecil (<$500/wallet) supaya TIDAK memicu whale_net_sell K227
    trades = [
        {"ts_epoch": now - 600, "kind": "buy", "volume_usd": 1400.0, "wallet": "0xB1"},
        {"ts_epoch": now - 500, "kind": "sell", "volume_usd": 400.0, "wallet": "0xS1"},
        {"ts_epoch": now - 450, "kind": "sell", "volume_usd": 350.0, "wallet": "0xS2"},
        {"ts_epoch": now - 400, "kind": "sell", "volume_usd": 250.0, "wallet": "0xS3"},
    ]
    seg.feed_trades("TOKK230", trades, symbol="T230", now=now, price=0.001)
    assert seg._GT_FLOW["tokk230"]["whale_net_sell"] is False
    seg.mark_candidate("TOKK230", 0.001, symbol="T230",
                       has_signal=True, ts=now - 24 * 3600)

    # mcap 50k → bucket >=10k → tier (50, 40) [SOL ladder 10k/100k/1M/10M];
    # mult 1.5 → would_size 75
    cand = seg.candidate_from_gt(cfg, "TOKK230", vol_ratio=1.8,
                                 liq_usd=50_000, mcap_usd=50_000,
                                 live_px=0.001, px_prev=0.001, ts=now)
    assert cand is not None
    refs = _conv_rows(conv, "size_ref")
    assert len(refs) == 1, refs
    r = refs[0]
    assert r["tier_usd"] == 50.0, r
    assert r["multiplier"] == 1.5, r
    assert r["would_size_usd"] == 75.0, r
    assert r["matched"] is None, r

    # pair 24j kemudian: fwd +20% NET → baseline 50×0.191=9.55; delta ×0.5=4.775
    row = seg.pair_gt("TOKK230", 0.0012, ts=now)
    assert row is not None and abs(row["fwd_ret_pct"] - 19.1) < 0.2, row
    prs = _conv_rows(conv, "pair")
    assert len(prs) == 1, prs
    p = prs[0]
    assert p["tier_usd"] == 50.0 and p["multiplier"] == 1.5
    assert abs(p["baseline_usd"] - 9.55) < 0.05, p
    assert abs(p["delta_usd"] - 4.775) < 0.05, p

    # size_ref terpakai sekali — pair kedua utk token sama tidak join lagi
    seg._GT_FLOW.clear()
    seg.feed_trades("TOKK230", trades, symbol="T230", now=now + 3600, price=0.001)
    seg.mark_candidate("TOKK230", 0.0012, symbol="T230",
                       has_signal=True, ts=now - 3600)
    seg.candidate_from_gt(cfg, "TOKK230", vol_ratio=1.8, liq_usd=50_000,
                          mcap_usd=50_000, live_px=0.0012, px_prev=0.001,
                          ts=now + 3600)
    seg.pair_gt("TOKK230", 0.0013, ts=now + 3600)
    assert len(_conv_rows(conv, "pair")) == 1


def test_k230_whale_downsizes_and_missing_tier():
    tmpdir = Path(tempfile.mkdtemp())
    conv = _setup(tmpdir)
    now = time.time()
    cfg = cfgmod.RegimeConfig()

    # whale net-sell → mult 0.5 meski stage-B juga terpenuhi
    trades = [
        {"ts_epoch": now - 600, "kind": "buy", "volume_usd": 1400.0, "wallet": "0xB1"},
        {"ts_epoch": now - 500, "kind": "sell", "volume_usd": 700.0, "wallet": "0xW1"},
        {"ts_epoch": now - 400, "kind": "sell", "volume_usd": 300.0, "wallet": "0xS1"},
    ]
    seg.feed_trades("TOKK231", trades, symbol="T231", now=now, price=0.001)
    assert seg._GT_FLOW["tokk231"]["whale_net_sell"] is True
    seg.mark_candidate("TOKK231", 0.001, symbol="T231",
                       has_signal=True, ts=now - 24 * 3600)
    seg.candidate_from_gt(cfg, "TOKK231", vol_ratio=2.0, liq_usd=50_000,
                          mcap_usd=50_000, live_px=0.001, px_prev=0.001, ts=now)
    r = _conv_rows(conv, "size_ref")[0]
    assert r["multiplier"] == 0.5 and r["would_size_usd"] == 25.0, r

    # mcap di bawah ambang terkecil (5k < 10k) → tier None → would_size None;
    # pair-nya baseline/delta None (tanpa crash)
    seg.mark_candidate("TOKK232", 0.001, symbol="T232",
                       has_signal=True, ts=now - 24 * 3600)
    seg.candidate_from_gt(cfg, "TOKK232", vol_ratio=1.0, liq_usd=50_000,
                          mcap_usd=5_000, live_px=0.001, px_prev=0.001, ts=now)
    r2 = [x for x in _conv_rows(conv, "size_ref") if x["token16"] == "tokk232"][0]
    assert r2["tier_usd"] is None and r2["would_size_usd"] is None, r2
    row = seg.pair_gt("TOKK232", 0.0011, ts=now)
    assert row is not None
    p2 = [x for x in _conv_rows(conv, "pair") if x["token16"] == "tokk232"][0]
    assert p2["baseline_usd"] is None and p2["delta_usd"] is None, p2


def test_k230_flag_off_no_write():
    tmpdir = Path(tempfile.mkdtemp())
    conv = _setup(tmpdir)
    now = time.time()
    cfg = cfgmod.RegimeConfig()
    old = os.environ.get("SIZING_CONVICTION_SHADOW")
    try:
        os.environ["SIZING_CONVICTION_SHADOW"] = "0"
        trades = [
            {"ts_epoch": now - 600, "kind": "buy", "volume_usd": 1400.0, "wallet": "0xB1"},
            {"ts_epoch": now - 500, "kind": "sell", "volume_usd": 1000.0, "wallet": "0xS1"},
        ]
        seg.feed_trades("TOKK233", trades, symbol="T233", now=now, price=0.001)
        seg.mark_candidate("TOKK233", 0.001, symbol="T233",
                           has_signal=True, ts=now - 24 * 3600)
        cand = seg.candidate_from_gt(cfg, "TOKK233", vol_ratio=1.8,
                                     liq_usd=50_000, mcap_usd=50_000,
                                     live_px=0.001, px_prev=0.001, ts=now)
        assert cand is not None                      # GT jsonl tetap jalan
        seg.pair_gt("TOKK233", 0.0011, ts=now)
        assert _conv_rows(conv) == []                # file ketiga NOL tulis
    finally:
        if old is None:
            os.environ.pop("SIZING_CONVICTION_SHADOW", None)
        else:
            os.environ["SIZING_CONVICTION_SHADOW"] = old
