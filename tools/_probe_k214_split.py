# -*- coding: utf-8 -*-
"""_probe_k214_split.py — [eval 01/12] split waktu shadow K214 (SOL) + trigger mix.

Read-only vs logs/regime_adaptive_exit.jsonl. Prereg K214: vonis n>=30 close
ber-cf, split 15/15. Ini cuma checkpoint n=12 (jangan flip).
"""
import json
import statistics
import datetime
from collections import Counter

PATH = "logs/regime_adaptive_exit.jsonl"
rows = [json.loads(l) for l in open(PATH, encoding="utf-8")]
closes = [r for r in rows if r.get("event") == "close"
          and r.get("cf_delta_pp") is not None]
closes.sort(key=lambda r: r["ts"])
n = len(closes)
half = n // 2
tr = [c["cf_delta_pp"] for c in closes[:half]]
oos = [c["cf_delta_pp"] for c in closes[half:]]
print(f"n={n} | TRAIN n={len(tr)} med {statistics.median(tr):+.2f} "
      f"sum {sum(tr):+.2f} menang {sum(1 for x in tr if x > 0)}/{len(tr)}")
print(f"     | OOS   n={len(oos)} med {statistics.median(oos):+.2f} "
      f"sum {sum(oos):+.2f} menang {sum(1 for x in oos if x > 0)}/{len(oos)}")
print(f"periode: "
      f"{datetime.datetime.fromtimestamp(closes[0]['ts']):%d/%m %H:%M} s/d "
      f"{datetime.datetime.fromtimestamp(closes[-1]['ts']):%d/%m %H:%M}")
ticks = [r for r in rows if r.get("event") == "tick"]
print("trigger tick:", Counter(t.get("action") for t in ticks))
# cf=14.81: outcome terburuk di sample — dari posisi mana?
worst = min(closes, key=lambda r: r["outcome_pct"])
print("worst outcome:", worst.get("token16"), f"{worst['outcome_pct']:+.2f}%",
      "cf", f"{worst['cf_delta_pp']:+.2f}pp")
