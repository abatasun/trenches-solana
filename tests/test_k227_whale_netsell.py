# -*- coding: utf-8 -*-
"""Test K227: whale net-sell shadow di feed GT (log-only, nol call baru)."""
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, r"D:\\bots\\trenches-solana\\src")

from regime import seller_exhaustion_gt as seg

def test_k227_whale_netsell():
    tmpdir = Path(tempfile.mkdtemp())
    seg.GT_FLOW_PATH = tmpdir / "k208_gt_flow.json"
    seg.GT_JSONL = tmpdir / "gt.jsonl"
    seg.CONV_JSONL = tmpdir / "conv.jsonl"   # [K230] isolasi lane conviction — jangan tulis file live
    seg._GT_FLOW.clear()

    now = time.time()
    WHALE = seg.WHALE_SELL_USD  # 500 prereg

    # 1) whale sell >= 500 dari SATU wallet → whale_net_sell True
    trades = [
        {"ts_epoch": now - 600, "kind": "sell", "volume_usd": 700.0, "wallet": "0xW1"},
        {"ts_epoch": now - 500, "kind": "sell", "volume_usd": 300.0, "wallet": "0xW2"},
        {"ts_epoch": now - 400, "kind": "buy", "volume_usd": 900.0, "wallet": "0xB1"},
    ]
    rec = seg.feed_trades("TOKK227", trades, symbol="T227", now=now, price=0.001)
    assert rec is not None, "feed gagal"
    assert rec["whale_sell_usd"] == 700.0, rec    # 0xW1=700 (>=500 whale); 0xW2=300 bukan
    assert rec["n_whale_sellers"] == 1, rec
    assert abs(rec["whale_sell_share"] - 0.7) < 1e-9, rec  # 700 / sell_1h 1000
    assert rec["whale_net_sell"] is True, rec     # share 0.7 >= 0.5 & n_whale 1

    # 2) tanpa whale (semua sell < 500) → False, share tetap terisi
    seg._GT_FLOW.clear()
    trades2 = [
        {"ts_epoch": now - 600, "kind": "sell", "volume_usd": 200.0, "wallet": "0xA"},
        {"ts_epoch": now - 500, "kind": "sell", "volume_usd": 100.0, "wallet": "0xB"},
        {"ts_epoch": now - 400, "kind": "buy", "volume_usd": 900.0, "wallet": "0xB1"},
    ]
    rec2 = seg.feed_trades("TOKK227b", trades2, symbol="T227b", now=now, price=0.001)
    assert rec2["whale_sell_usd"] == 0.0 and rec2["n_whale_sellers"] == 0
    assert rec2["whale_net_sell"] is False and rec2["whale_sell_share"] == 0.0

    # 3) window kosong sisi sell → share None, net False (tanpa crash)
    seg._GT_FLOW.clear()
    trades3 = [{"ts_epoch": now - 100, "kind": "buy", "volume_usd": 300.0, "wallet": "0xB1"}]
    rec3 = seg.feed_trades("TOKK227c", trades3, symbol="T227c", now=now, price=0.001)
    assert rec3["whale_sell_share"] is None and rec3["whale_net_sell"] is False

    # 4) event lama tanpa key "w" (kompatibilitas mundur) → tidak crash
    seg._GT_FLOW.clear()
    seg._GT_FLOW["tokk227d|_events"] = [
        {"ts": now - 300, "buy": 0.0, "sell": 800.0},          # tanpa "w"
    ]
    rec4 = seg.feed_trades("TOKK227d", [], symbol="T227d", now=now, price=0.001)
    assert rec4 is not None and rec4["whale_net_sell"] is False
    assert rec4["whale_sell_share"] == 0.0   # sell_1h=800, whale=0

    # 5) whale fields terbawa ke snapshot kandidat
    seg._GT_FLOW.clear()
    trades5 = [
        {"ts_epoch": now - 600, "kind": "sell", "volume_usd": 900.0, "wallet": "0xW9"},
        {"ts_epoch": now - 500, "kind": "buy", "volume_usd": 400.0, "wallet": "0xB1"},
    ]
    seg.feed_trades("TOKK227e", trades5, symbol="T227e", now=now, price=0.001)
    c = seg.candidate_from_gt(None, "TOKK227e", live_px=0.001, px_prev=0.001, ts=now + 1)
    assert c is not None and c["whale_net_sell"] is True, c
    assert c["whale_sell_share"] == 1.0, c

    # 6) px_chg_pct di jsonl flow row saat harga berubah antar cycle
    seg._GT_FLOW.clear()
    seg.feed_trades("TOKK227f", [
        {"ts_epoch": now - 600, "kind": "buy", "volume_usd": 300.0, "wallet": "0xB1"},
    ], now=now, price=0.001)
    seg.feed_trades("TOKK227f", [
        {"ts_epoch": now + 300, "kind": "buy", "volume_usd": 300.0, "wallet": "0xB1"},
    ], now=now + 600, price=0.0011)
    rows = [json.loads(l) for l in open(seg.GT_JSONL, encoding="utf-8")]
    flow_rows = [r for r in rows if r["event"] == "flow_gt" and r["token16"] == "tokk227f"]
    assert flow_rows and "px_chg_pct" in flow_rows[-1], flow_rows[-1] if flow_rows else rows
    assert abs(flow_rows[-1]["px_chg_pct"] - 10.0) < 0.01  # 0.0011/0.001 - 1 = +10%

    # 7) pair_gt membawa whale fields (kandidat → pair 20-72j)
    seg._GT_FLOW.clear()
    seg.feed_trades("TOKK227g", [
        {"ts_epoch": now - 600, "kind": "sell", "volume_usd": 600.0, "wallet": "0xW7"},
        {"ts_epoch": now - 500, "kind": "buy", "volume_usd": 300.0, "wallet": "0xB1"},
    ], symbol="T227g", now=now, price=0.002)
    seg.mark_candidate("TOKK227g", 0.002, symbol="T227g", score=50, has_signal=False, ts=now)
    p = seg.pair_gt("TOKK227g", 0.0024, ts=now + 24 * 3600)
    assert p is not None and p["whale_net_sell"] is True, p

    print("K227 test: 7/7 PASS")
    print("K227 test: 7/7 PASS")
