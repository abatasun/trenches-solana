# -*- coding: utf-8 -*-
"""PnL per wallet mirror — untuk RUN_MIRROR_WINDOW.bat (K71i)."""
import csv, os
ROOT = r"C:/Users/akunp/.cursor/projects/empty-window/trenches-playbook-bot"
capital = 1000.0
path = os.path.join(ROOT, "logs", "follower_journal.csv")
w = {}
try:
    for r in csv.DictReader(open(path, encoding="utf-8-sig", errors="ignore")):
        if r["event_kind"] != "SELL" or not r.get("outcome_pct"):
            continue
        try:
            oc = float(r["outcome_pct"])
        except Exception:
            continue
        if abs(oc) > 10000:  # K71e unit-sanity
            continue
        tag = (r.get("wallet_tag") or r["wallet"][:12]).strip()
        d = w.setdefault(tag, [0, 0.0, 0])
        d[0] += 1
        d[1] += capital * oc / 100
        if oc > 0:
            d[2] += 1
except FileNotFoundError:
    print("journal belum ada")

print(f"{'WALLET':<20} {'n':>4} {'WR%':>4} {'PnL $':>12}")
print("-" * 44)
for tag, (n, pnl, wins) in sorted(w.items(), key=lambda x: -x[1][1]):
    grade = "A" if pnl > 1000 else ("B" if pnl > -3000 else "C")
    wr = wins / n * 100 if n else 0
    print(f"[{grade}] {tag[:16]:<16} {n:>4} {wr:>4.0f} {pnl:>+12,.0f}")
print("-" * 44)
tot = sum(v[1] for v in w.values())
tn = sum(v[0] for v in w.values())
print(f"{'TOTAL':<20} {tn:>4}      {tot:>+12,.0f}")
