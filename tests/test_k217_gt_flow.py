# -*- coding: utf-8 -*-
"""Test K217: sumber flow alternatif GT utk SOL — dua sisi selalu terisi."""
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, r"D:\bots\trenches-solana\src")

from regime import seller_exhaustion_gt as seg

tmpdir = Path(tempfile.mkdtemp())
seg.GT_FLOW_PATH = tmpdir / "k208_gt_flow.json"
seg.GT_JSONL = tmpdir / "gt.jsonl"
seg.CONV_JSONL = tmpdir / "conv.jsonl"   # [K230] isolasi lane conviction — jangan tulis file live
seg._GT_FLOW.clear()

now = time.time()

# 1) feed trades dua sisi (yang jadi masalah K28: satu sisi kosong)
# Simulasi token AKTIF: trade tiap <1 jam agar window gulir 1j selalu berisi.
trades = [
    {"ts_epoch": now - 600, "kind": "buy", "volume_usd": 900.0, "wallet": "0xA"},
    {"ts_epoch": now - 500, "kind": "buy", "volume_usd": 700.0, "wallet": "0xB"},
    {"ts_epoch": now - 400, "kind": "sell", "volume_usd": 500.0, "wallet": "0xC"},
]
rec = seg.feed_trades("TOK1", trades, symbol="T1", now=now, price=0.001)
assert rec is not None and rec["buy"] == 1600.0 and rec["sell"] == 500.0, rec
assert rec["n_buyers"] == 2 and rec["n_sellers"] == 1
assert rec["cvd"] == 1100.0

# 2) cycle kedua (30 menit kemudian — token aktif) → snapshot dipindah ke
#    |prev; delta tetap None (butuh 2 titik). Window gulir: event cycle-1
#    (umur ~30-40m) masih <1j → tetap kept.
trades2 = [
    {"ts_epoch": now + 1500, "kind": "sell", "volume_usd": 100.0, "wallet": "0xC"},
]
rec2 = seg.feed_trades("TOK1", trades2, symbol="T1", now=now + 1800, price=0.0009)
assert rec2 is not None, "cycle-2 gagal"
assert rec2["d_sellers"] is None, "delta terisi terlalu cepat (butuh 2 titik)"
assert rec2["bs_1h"] is not None, "window gulir gagal: bs_1h None padahal 2 sisi <1j"
# buy_1h = 1600, sell_1h = 600 → bs_1h = 2.667
assert abs(rec2["bs_1h"] - (1600.0 / 600.0)) < 0.01, rec2

# 2b) cycle ketiga (30m lagi) → d_sellers TERISI (semantik K208: prev vs prevprev)
#     Window gulir cycle-3: event c1 (ts now-600..-400) umur ~4200s > 1j →
#     dibuang; event c2 (ts now+1500, umur 35m) kept + event c3 →
#     buy_1h = 300, sell_1h = 100 → bs_1h = 3.0 (bukan 1900/600!)
trades3 = [
    {"ts_epoch": now + 3300, "kind": "buy", "volume_usd": 300.0, "wallet": "0xA"},
]
rec3 = seg.feed_trades("TOK1", trades3, symbol="T1", now=now + 3600, price=0.00095)
assert rec3 is not None and rec3["d_sellers"] is not None, "delta tetap None di cycle-3"
assert rec3["d_buyers"] is not None
assert rec3["bs_1h"] is not None and abs(rec3["bs_1h"] - 3.0) < 0.01, rec3

# 3) candidate: bs dari WINDOW GULIR terisi — akar masalah K28-SOL tertangani
c = seg.candidate_from_gt(None, "TOK1", live_px=0.00095, px_prev=0.00095, ts=now + 3601)
assert c is not None and c["bs_ratio"] is not None, "bs None — window gulir gagal"
assert c["flow_fresh"] is True

# 4) persist: load ulang dari disk (simulasi restart)
seg._GT_FLOW.clear()
seg._load()
c2 = seg.candidate_from_gt(None, "TOK1", live_px=0.0009, px_prev=0.001, ts=now + 7202)
assert c2 is not None and c2["bs_ratio"] is not None, "state hilang setelah restart"

# 5) pair lifecycle
seg.mark_candidate("TOK1", 0.0009, "T1", ts=now)
# umur 20-72j
row = seg.pair_gt("TOK1", 0.0012, ts=now + 25 * 3600)
assert row is not None and row["event"] == "pair_gt", "pair gagal"
assert abs(row["fwd_ret_pct"] - ((0.0012 / 0.0009 - 1) * 100 - seg.COST_PCT)) < 0.02

# 6) stats dua sisi
st = seg.flow_stats()
assert st["recs"] >= 1 and st["both_sides"] >= 1

print("K217 GT-flow tests: 6/6 PASS")
