# -*- coding: utf-8 -*-
"""_probe_dlane_0411.py — lane D_MIGRATED masih hidup? (read-only).
Cek: BUY/SELL D per 7 hari terakhir, BUY D terakhir, deteksi regime→D masih jalan
(NOTE 'regime change'), dan pesan suspend K94/K129 di log live."""
import csv, re, sys, os
from datetime import datetime, timezone, timedelta
from collections import Counter

WIB = timezone(timedelta(hours=7))
J = "logs/regime_journal.csv"
rows = list(csv.DictReader(open(J, encoding="utf-8-sig", errors="ignore")))
now = max(int(float(r["ts"])) for r in rows if r.get("ts"))
print(f"now(jurnal) = {datetime.fromtimestamp(now, WIB):%d/%m %H:%M} WIB")

def bucket(ts):
    d = datetime.fromtimestamp(ts, WIB)
    age_d = (now - ts)/86400
    if age_d <= 1: return "24j"
    if age_d <= 7: return "7d"
    if age_d <= 14: return "8-14d"
    if age_d <= 30: return "15-30d"
    return ">30d"

order = [">30d", "15-30d", "8-14d", "7d", "24j"]
cnt = {b: Counter() for b in order}
last_buy = last_sell = last_note_d = None
chg = Counter()
for r in rows:
    k = (r.get("event_kind") or "")
    reg = r.get("regime") or ""
    ts = int(float(r["ts"])) if r.get("ts") else None
    if reg == "D_MIGRATED" and k in ("BUY", "SELL"):
        cnt[bucket(ts)][k] += 1
        if k == "BUY": last_buy = max(last_buy or 0, ts)
        if k == "SELL": last_sell = max(last_sell or 0, ts)
    if k == "NOTE":
        msg = r.get("msg") or ""
        m = re.search(r"regime change \w+→D_MIGRATED", msg)
        if m:
            cnt[bucket(ts)]["NOTE→D"] += 1
            last_note_d = max(last_note_d or 0, ts)

print("\nD_MIGRATED per bucket:")
for b in order:
    c = cnt[b]
    print(f"  {b:>7}: BUY={c['BUY']:3d} SELL={c['SELL']:3d} NOTE→D={c['NOTE→D']:3d}")

def fmt(ts):
    return f"{datetime.fromtimestamp(ts, WIB):%d/%m %H:%M} WIB ({(now-ts)/86400:.1f}h lalu)" if ts else "—"

print(f"\nBUY D terakhir   : {fmt(last_buy)}")
print(f"SELL D terakhir  : {fmt(last_sell)}")
print(f"NOTE →D terakhir : {fmt(last_note_d)}")

# posisi D yang masih open (BUY terakhir > SELL terakhir per token)
last_evt = {}
for r in rows:
    k = (r.get("event_kind") or "")
    if k in ("BUY", "SELL") and (r.get("regime") or "") == "D_MIGRATED" and r.get("ts"):
        last_evt[(r.get("token") or "")[:16].lower()] = (k, int(float(r["ts"])), r.get("symbol") or "")
open_d = [(t, v) for t, v in last_evt.items() if v[0] == "BUY"]
print(f"\nposisi D open (BUY terakhir tanpa SELL): {len(open_d)}")
for t, v in sorted(open_d, key=lambda x: -x[1][1])[:5]:
    print(f"  {v[2][:12]:12s} {t} BUY {fmt(v[1])}")

# log live: pesan suspend K94/K129 + BUY D attempt
log = "logs/regime_live.log"
if os.path.exists(log):
    sus = buy_d = 0
    sample = ""
    with open(log, encoding="utf-8", errors="ignore") as f:
        for line in f:
            if "K94" in line and "di-suspend" in line:
                sus += 1
                sample = line.strip()[:120]
            if re.search(r"D_MIGRATED", line) and ("BUY" in line or "entry" in line.lower()):
                buy_d += 1
    print(f"\nlog live: suspend K94 x{sus} | baris D_MIGRATED+entry x{buy_d}")
    print(f"  contoh: {sample}")
