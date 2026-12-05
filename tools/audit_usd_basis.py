# -*- coding: utf-8 -*-
"""Profil baris SELL yang melanggar kontrak K80 (usd != $1000 x pct/100).
Read-only: hanya membaca logs/regime_journal.csv dan mencetak statistik.
"""
import csv
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

CAP = 1000.0
JP = "logs/regime_journal.csv"


def f(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def main():
    with open(JP, encoding="utf-8-sig", errors="ignore") as fh:
        rows = list(csv.DictReader(fh))

    bad, good = [], []
    for r in rows:
        if (r.get("event_kind") or "").upper() != "SELL":
            continue
        pct, usd = f(r.get("outcome_pct")), f(r.get("usd"))
        if abs(pct) <= 1.0:
            continue
        exp = abs(pct) / 100.0 * CAP
        err = abs(abs(usd) - exp) / exp if exp else 0.0
        rec = {
            "ts": int(f(r.get("ts"))),
            "token": (r.get("token") or "?")[:10],
            "symbol": (r.get("symbol") or "?"),
            "regime": r.get("regime") or "?",
            "kind": r.get("event_kind"),
            "price": r.get("price"),
            "pct": pct,
            "usd": usd,
            "impl_cap": round(abs(usd) / (abs(pct) / 100.0)) if pct else 0,
            "sign_bad": (usd > 0) != (pct > 0),
            "msg": (r.get("msg") or "")[:70],
        }
        (bad if err > 0.05 else good).append(rec)

    print(f"SELL total(debris |pct|>1%): {len(bad)+len(good)} | violations: {len(bad)} | clean: {len(good)}")

    def month(ts):
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m") if ts else "?"

    print("\n-- violations per bulan (UTC) --")
    for k, v in sorted(Counter(month(b["ts"]) for b in bad).items()):
        print(f"  {k}: {v}")
    print("-- clean per bulan (UTC) --")
    for k, v in sorted(Counter(month(g["ts"]) for g in good).items()):
        print(f"  {k}: {v}")

    print("\n-- violations per regime (lane) --")
    for k, v in Counter(b["regime"] for b in bad).most_common():
        print(f"  {k}: {v}")
    print("-- clean per regime (lane) --")
    for k, v in Counter(g["regime"] for g in good).most_common():
        print(f"  {k}: {v}")

    print(f"\n-- sign mismatch (usd vs pct beda tanda): {sum(b['sign_bad'] for b in bad)} dari {len(bad)}")

    buckets = defaultdict(int)
    for b in bad:
        c = b["impl_cap"]
        key = ("<=250" if c <= 250 else "250-500" if c <= 500 else
               "500-1200" if c <= 1200 else "1200-3500" if c <= 3500 else ">3500")
        buckets[key] += 1
    print("-- implied_capital (USD yang tersirat) --")
    for k in ["<=250", "250-500", "500-1200", "1200-3500", ">3500"]:
        if buckets[k]:
            print(f"  {k}: {buckets[k]}")

    print("\n-- 25 contoh violation terbaru --")
    for b in sorted(bad, key=lambda x: -x["ts"])[:25]:
        dt = datetime.fromtimestamp(b["ts"], timezone.utc).strftime("%d/%m %H:%M")
        print(f"  {dt} {b['token']:10} {b['symbol'][:12]:12} {b['regime'][:14]:14} "
              f"pct={b['pct']:+8.2f}% usd={b['usd']:+9.2f} impl=${b['impl_cap']:>6} "
              f"{'SIGN!' if b['sign_bad'] else '     '} {b['msg']}")

    print("\n-- 8 contoh clean (kontrol) --")
    for g in sorted(good, key=lambda x: -x["ts"])[:8]:
        dt = datetime.fromtimestamp(g["ts"], timezone.utc).strftime("%d/%m %H:%M")
        print(f"  {dt} {g['symbol'][:12]:12} {g['regime'][:14]:14} pct={g['pct']:+8.2f}% usd={g['usd']:+9.2f}")


if __name__ == "__main__":
    sys.exit(main())
