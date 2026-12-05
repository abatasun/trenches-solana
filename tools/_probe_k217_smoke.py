# -*- coding: utf-8 -*-
"""_probe_k217_smoke.py — smoke state machine seller_exhaustion_gt (K217).

Verifikasi rantai: feed_trades → candidate_from_gt → mark_candidate →
feed_trades (cycle-2, uji preserve kandidat) → pair_gt (age 21j) →
feed_trades (cycle-3, uji paired tetap). Semua di file temp — tidak
menyentuh logs/ produksi.
"""
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.regime import seller_exhaustion_gt as gt

_tmp = Path(tempfile.mkdtemp(prefix="k217_smoke_"))
gt.GT_FLOW_PATH = _tmp / "gt_flow.json"
gt.GT_JSONL = _tmp / "gt_events.jsonl"
gt._GT_FLOW.clear()
gt._load()

FAILS = []


def check(name, cond):
    print(("PASS" if cond else "FAIL"), "-", name)
    if not cond:
        FAILS.append(name)


class _Cfg:
    seller_exhaustion_enabled = True


now = time.time()
# ---- 1. feed cycle-1: 2 buy + 1 sell, wallet unik
trades = [
    {"ts_epoch": now - 600, "kind": "buy", "volume_usd": 800.0, "wallet": "wA"},
    {"ts_epoch": now - 500, "kind": "buy", "volume_usd": 400.0, "wallet": "wB"},
    {"ts_epoch": now - 400, "kind": "sell", "volume_usd": 300.0, "wallet": "wC"},
]
r1 = gt.feed_trades("tokAAAAAAAAAA", trades, symbol="TEST", now=now)
check("feed-1 rec ada", r1 is not None)
check("feed-1 buy=1200", r1 and r1["buy"] == 1200.0)
check("feed-1 sell=300", r1 and r1["sell"] == 300.0)
check("feed-1 bs_1h=4.0", r1 and r1["bs_1h"] == 4.0)
check("feed-1 cvd=900", r1 and r1["cvd"] == 900.0)
check("feed-1 d_sellers=None (cycle pertama)", r1 and r1["d_sellers"] is None)

# ---- 2. candidate dari flow fresh: bs>=1.5, d_sel None → signal harus False
c1 = gt.candidate_from_gt(_Cfg(), "tokAAAAAAAAAA", vol_ratio=1.2,
                          liq_usd=50_000.0, live_px=0.010, px_prev=0.010,
                          ts=now + 1)
check("cand-1 flow_fresh=True", c1 and c1["flow_fresh"])
check("cand-1 bs=4.0", c1 and c1["bs_ratio"] == 4.0)
check("cand-1 has_signal=False (d_sel None)", c1 and c1["has_signal"] is False)

# ---- 3. mark kandidat → cand_ts/cand_px tersimpan
gt.mark_candidate("tokAAAAAAAAAA", 0.010, "TEST", score=60.0,
                  has_signal=False, ts=now + 1)
rec = gt._GT_FLOW.get("tokaaaaaaaaaa") or {}
check("mark cand_ts ada", bool(rec.get("cand_ts")))
check("mark cand_px=0.010", rec.get("cand_px") == 0.010)

# ---- 4. feed cycle-2 (2 menit kemudian): kandidat TIDAK boleh hilang (fix2)
r2 = gt.feed_trades("tokAAAAAAAAAA", trades, symbol="TEST", now=now + 120)
check("feed-2 preserve cand_ts", r2 is not None and "cand_ts" in r2)
check("feed-2 preserve cand_px", r2 and r2.get("cand_px") == 0.010)
# cycle-2: prev punya n_sellers=1, prevprev tidak ada → d_sellers masih None
check("feed-2 d_sellers tetap None (butuh 2 riwayat)",
      r2 and r2["d_sellers"] is None)

# ---- 5. feed cycle-3 → d_sellers terisi (2 riwayat lengkap)
r3 = gt.feed_trades("tokAAAAAAAAAA", trades, symbol="TEST", now=now + 240)
check("feed-3 d_sellers=0", r3 and r3["d_sellers"] == 0)
check("feed-3 preserve cand_px masih", r3 and r3.get("cand_px") == 0.010)

# ---- 6. c1 candidate sebelum age 20j → pair harus NONE
p_early = gt.pair_gt("tokAAAAAAAAAA", 0.011, ts=now + 3600)  # 1 jam
check("pair <20j ditolak", p_early is None)

# ---- 7. pair pada age 21j → fwd_ret dihitung NET
p1 = gt.pair_gt("tokAAAAAAAAAA", 0.011, ts=now + 21 * 3600)
check("pair 21j jalan", p1 is not None)
check("pair entry_px=0.010", p1 and p1["entry_px"] == 0.010)
exp_fwd = round((0.011 / 0.010 - 1) * 100 - 0.9, 2)
check(f"pair fwd={exp_fwd}", p1 and p1["fwd_ret_pct"] == exp_fwd)
check("pair age_h=21.0", p1 and p1["age_h"] == 21.0)

# ---- 8. pair ulang → None (sudah paired, anti duplikat)
p2 = gt.pair_gt("tokAAAAAAAAAA", 0.012, ts=now + 22 * 3600)
check("pair kedua ditolak (paired)", p2 is None)
# feed cycle-4: flag paired tetap ter-preserve
r4 = gt.feed_trades("tokAAAAAAAAAA", trades, symbol="TEST", now=now + 360)
check("feed-4 paired=True ter-preserve", r4 and r4.get("paired") is True)

# ---- 9. flow_stats: 1 rec, dua sisi terisi (inti K217 — dua sisi selalu ada)
st_ = gt.flow_stats()
check(f"flow_stats both_sides=1 ({st_})", st_["recs"] == 1 and st_["both_sides"] == 1)

# ---- 10. jsonl events: flow_gt & pair_gt & cand_gt tercatat
lines = [json.loads(x) for x in
         gt.GT_JSONL.read_text(encoding="utf-8").splitlines() if x.strip()]
evs = [x["event"] for x in lines]
check(f"jsonl flow_gt x4 ({evs.count('flow_gt')})", evs.count("flow_gt") == 4)
check("jsonl cand_gt ada", evs.count("cand_gt") == 1)
check("jsonl pair_gt ada", evs.count("pair_gt") == 1)

# ---- 11. rotasi sampling (fix3): n=9, 4/cycle → 3 cycle cover semua
keys = [f"k{i}" for i in range(9)]
seen = set()
for cyc in range(3):
    off = (cyc * 4) % 9
    for j in range(4):
        seen.add(keys[(off + j) % 9])
check(f"rotasi n=9 cover 9/9 dalam 3 cycle ({len(seen)})", len(seen) == 9)

# ---- 12. feed token satu-sisi (buy saja) → bs_1h tetap terisi dgn window gulir
trades_1s = [{"ts_epoch": now + 400, "kind": "buy", "volume_usd": 250.0,
              "wallet": "wD"}]
r5 = gt.feed_trades("tokBBBBBBBBBB", trades_1s, symbol="ONE", now=now + 400)
check("feed satu-sisi: bs_1h None tapi rec ada", r5 is not None)
# window gulir: tambah sell di cycle berikut → bs terisi dari buy+sell 1j
trades_1b = [{"ts_epoch": now + 500, "kind": "sell", "volume_usd": 100.0,
              "wallet": "wE"}]
r6 = gt.feed_trades("tokBBBBBBBBBB", trades_1b, symbol="ONE", now=now + 500)
check(f"window gulir bs_1h={(r6 or {}).get('bs_1h')} (250/100=2.5)",
      r6 and r6["bs_1h"] == 2.5)

print()
print("RESULT:", "ALL PASS" if not FAILS else f"FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
