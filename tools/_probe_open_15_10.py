# -*- coding: utf-8 -*-
import csv, json, glob, os, sys
sys.path.insert(0, "tools")
rows = list(csv.DictReader(open("logs/regime_journal.csv", encoding="utf-8-sig", newline="")))
last = {}
for r in rows:
    k = (r.get("event_kind") or "").strip()
    if k in ("BUY", "SELL", "DCA-FILL") and r.get("ts"):
        last[(r["token"] or "")[:16].lower()] = (k, r)
opens = [(t, v) for t, v in last.items() if v[0] in ("BUY", "DCA-FILL")]
info = json.load(open("data/gmgn_cache_info.json", encoding="utf-8")) if os.path.exists("data/gmgn_cache_info.json") else {}
import time
now = time.time()
for t, (k, r) in opens:
    sym, reg = r.get("symbol"), r.get("regime")
    ts = int(float(r["ts"])); u = r.get("usd"); px_e = r.get("price")
    full = None
    for f in glob.glob("logs/regime_state/" + t + "*.json"):
        full = os.path.basename(f)[:-5]
    px_live = None; age = None
    if full:
        rec = info.get("info|robinhood:" + full) or {}
        d = rec.get("data") or {}
        p = (d.get("price") or {}).get("price")
        if p:
            px_live = float(p)
            age = (now - rec.get("_ts", 0))/3600
    pct = (px_live/float(px_e)-1)*100 if (px_live and px_e) else None
    umur_h = (time.time() - (ts + 1789000000))/3600 if False else (time.time() - ts)/3600
    print(f"open {k} {sym} {reg} ts={ts} umur={umur_h:.1f}j usd={u} entry_px={px_e} live_px={px_live} age_cache={age and round(age,1)}j floating={pct is not None and round(pct,2)}%")
print("n_open=", len(opens))
