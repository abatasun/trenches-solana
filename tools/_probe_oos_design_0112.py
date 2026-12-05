# K-lane OOS fase DESAIN — C_POSTPUMP, HANYA 28-29/11 WIB. Jangan intip data setelahnya.
import csv, datetime, json, statistics
from collections import defaultdict

J = r"D:/bots/trenches-solana/logs/regime_journal.csv"
WIB = datetime.timezone(datetime.timedelta(hours=7))
CUT = datetime.datetime(2026, 11, 30, 0, 0, tzinfo=WIB).timestamp()  # desain: ts < CUT

rows = []
with open(J, encoding="utf-8") as f:
    for r in csv.reader(f):
        if len(r) > 32 and r[3] == "C_POSTPUMP" and r[4] in ("BUY", "SELL"):
            rows.append(r)

buys = {}
for r in rows:
    if r[4] == "BUY":
        buys.setdefault(r[1], r)  # BUY pertama per mint

trades = []
for r in rows:
    if r[4] != "SELL":
        continue
    b = buys.get(r[1])
    if not b:
        continue
    ts_s = float(r[0])
    if ts_s >= CUT:
        continue  # blind: desain hanya lihat sebelum 30/11
    note = b[8]
    tier = "MICRO" if "MICRO" in note else ("SMALL" if "SMALL" in note else ("MID" if "MID" in note else "?"))
    try:
        retrace = float(b[12])
    except (ValueError, IndexError):
        retrace = None
    try:
        mcap = float(b[14])
    except (ValueError, IndexError):
        mcap = None
    try:
        hold = float(r[18])
    except (ValueError, IndexError):
        hold = None
    trades.append({
        "sym": r[2], "day": datetime.datetime.fromtimestamp(ts_s, WIB).strftime("%m-%d"),
        "pnl": float(r[6] or 0), "pct": float(r[7] or 0), "tier": tier,
        "retrace": retrace, "mcap": mcap, "exit": r[32], "hold": hold,
        "entry_h": datetime.datetime.fromtimestamp(float(b[0]), WIB).hour,
    })

print(f"n desain = {len(trades)} (28-29/11)")
def block(title, keyfn, fmt=lambda v: v):
    groups = defaultdict(list)
    for t in trades:
        k = keyfn(t)
        if k is None:
            continue
        groups[k].append(t["pnl"])
    print(f"--- {title} ---")
    for k in sorted(groups, key=str):
        pn = groups[k]
        w = [p for p in pn if p > 0]
        gp, gl = sum(w), abs(sum(p for p in pn if p < 0))
        pf = gp / gl if gl else float("inf")
        print(f"  {fmt(k)!s:<16} n={len(pn):<3} sum={sum(pn):+8.2f} WR={len(w)/len(pn)*100:3.0f}% PF={pf:.2f}")

block("TIER", lambda t: t["tier"])
block("MCAP entry", lambda t: ("<50k" if t["mcap"] < 50_000 else
                               "50-150k" if t["mcap"] < 150_000 else
                               "150-400k" if t["mcap"] < 400_000 else
                               ">=400k" if t["mcap"] is not None else None),
      lambda v: v)
block("RETRACE entry", lambda t: ("<70%" if t["retrace"] < 70 else
                                  "70-80%" if t["retrace"] < 80 else
                                  ">=80%" if t["retrace"] is not None else None))
block("EXIT kind", lambda t: t["exit"])
block("JAM entry (WIB)", lambda t: "00-07" if t["entry_h"] < 8 else ("08-15" if t["entry_h"] < 16 else "16-23"))

# korelasi cepat retrace vs pnl
xs = [(t["retrace"], t["pnl"]) for t in trades if t["retrace"] is not None]
if len(xs) > 5:
    mx = statistics.mean(x for x, _ in xs); my = statistics.mean(p for _, p in xs)
    num = sum((x - mx) * (p - my) for x, p in xs)
    den = (sum((x - mx) ** 2 for x, _ in xs) * sum((p - my) ** 2 for _, p in xs)) ** 0.5
    print(f"korelasi retrace~pnl: {num/den:+.2f}")
worst = sorted(trades, key=lambda t: t["pnl"])[:8]
print("--- 8 terburuk ---")
for t in worst:
    print(f"  {t['sym']:<10} {t['pnl']:+7.2f} tier={t['tier']:<6} retrace={t['retrace']} mcap={t['mcap'] and int(t['mcap'])} exit={t['exit']}")
best = sorted(trades, key=lambda t: -t["pnl"])[:5]
print("--- 5 terbaik ---")
for t in best:
    print(f"  {t['sym']:<10} {t['pnl']:+7.2f} tier={t['tier']:<6} retrace={t['retrace']} mcap={t['mcap'] and int(t['mcap'])} exit={t['exit']}")
