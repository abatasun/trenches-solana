import csv, sys
from collections import Counter

BAND = 50.0

def pairs(path, label):
    ent, out = {}, []
    try:
        rows = list(csv.DictReader(open(path, encoding="utf-8-sig")))
    except FileNotFoundError:
        return out
    for r in rows:
        k, ev = r.get("token"), r.get("event_kind")
        msg = (r.get("msg") or "")[:46]
        try:
            px = float(r.get("price") or 0)
        except ValueError:
            continue
        if ev == "BUY" and px > 0:
            ent[k] = px
        elif ev == "SELL" and px > 0 and ent.get(k, 0) > 0:
            out.append((k, r.get("symbol"), r.get("regime"), ent[k], px, px / ent[k],
                        r.get("outcome_pct"), r.get("usd"), msg))
    return out

for path, label in (("logs/regime_journal.csv", "UTAMA"),
                    ("logs/regime_shadow_journal.csv", "SHADOW C")):
    p = pairs(path, label)
    if not p:
        print(f"\n=== {label}: tak ada pasangan ==="); continue
    hist = Counter()
    junk = []
    for k, sym, rg, e, x, ratio, pct, usd, msg in p:
        if ratio > BAND or ratio < 1 / BAND:
            hist["JUNK (>|50x|)"] += 1; junk.append((ratio, sym, rg, e, x, pct, usd, msg))
        elif ratio < 0.02:
            hist["0.02-0.5x"] += 1
        elif ratio < 0.5:
            hist["0.5-1x"] += 1
        elif ratio <= 2:
            hist["1-2x"] += 1
        else:
            hist["2-50x"] += 1
    print(f"\n=== {label}: {len(p)} pasangan BUY->SELL ===")
    for b in ("JUNK (>|50x|)", "0.02-0.5x", "0.5-1x", "1-2x", "2-50x"):
        if hist[b]:
            print(f"  {b:16s} {hist[b]:4d}")
    print(f"  -> band 50x MENYALA pada {hist['JUNK (>|50x|)']} baris "
          f"({100*hist['JUNK (>|50x|)']/len(p):.1f}%)")
    for ratio, sym, rg, e, x, pct, usd, msg in sorted(junk)[:14]:
        print(f"     {str(sym):12s} {str(rg):12s} entry {e:<12.8f} exit {x:<12.8f} "
              f"rasio {ratio:>12.3g}  {str(pct):>8s}  {str(usd):>9s}")
