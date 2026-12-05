# K-lane OOS exit: TRAIL_LIVE vs TP per lane (B vs C) + giveback peak
# Journal-only. Counterfactual lebar-trail TIDAK dihitung di sini (butuh bar path).
import csv, datetime, re, statistics
from collections import defaultdict

J = r"D:/bots/trenches-solana/logs/regime_journal.csv"
WIB = datetime.timezone(datetime.timedelta(hours=7))

rows = []
with open(J, encoding="utf-8") as f:
    for r in csv.reader(f):
        if len(r) > 32 and r[4] in ("BUY", "SELL"):
            rows.append(r)

buys = {}
for r in rows:
    if r[4] == "BUY":
        buys.setdefault(r[1], r)

def fnum(s, d=None):
    try:
        return float(s)
    except (TypeError, ValueError):
        return d

trades = []
for r in rows:
    if r[4] != "SELL":
        continue
    b = buys.get(r[1])
    if not b:
        continue
    entry_px = fnum(b[5])
    sell_px = fnum(r[5])
    peak = None
    m = re.search(r"peak \$([0-9.eE+-]+)", r[8])
    if m:
        peak = fnum(m.group(1))
    rec = {
        "lane": r[3], "day": datetime.datetime.fromtimestamp(float(r[0]), WIB).strftime("%m-%d"),
        "sym": r[2], "pnl": fnum(r[6], 0.0), "pct": fnum(r[7], 0.0),
        "exit": r[32], "hold": fnum(r[18]),
        "peak_pct": (peak / entry_px - 1) * 100 if (peak and entry_px) else None,
        "final_pct": (sell_px / entry_px - 1) * 100 if (sell_px and entry_px) else None,
    }
    if rec["peak_pct"] is not None and rec["final_pct"] is not None:
        rec["giveback"] = rec["peak_pct"] - rec["final_pct"]
    trades.append(rec)

def rep(sel, label):
    pn = [t["pnl"] for t in sel]
    w = [p for p in pn if p > 0]
    gp, gl = sum(w), abs(sum(p for p in pn if p < 0))
    pf = gp / gl if gl else float("inf")
    wr = len(w) / len(pn) * 100 if pn else 0
    print(f"{label:<34} n={len(pn):<4} sum={sum(pn):+9.2f} WR={wr:3.0f}% PF={pf:.2f}")

print("=== EXIT x LANE (4 hari penuh) ===")
for lane in ("C_POSTPUMP", "B_MOMENTUM", "DEAD", "DISCOVERY", "A_EARLY"):
    sel = [t for t in trades if t["lane"] == lane]
    if not sel:
        continue
    print(f"--- {lane} ---")
    for ek in sorted({t["exit"] for t in sel}):
        rep([t for t in sel if t["exit"] == ek], f"  {ek}")

print()
print("=== B_MOMENTUM semua trade (n kecil, telanjang) ===")
for t in sorted((t for t in trades if t["lane"] == "B_MOMENTUM"), key=lambda x: x["day"]):
    gb = f"giveback={t.get('giveback', float('nan')):.1f}%" if "giveback" in t else ""
    print(f"  {t['day']} {t['sym']:<10} {t['pnl']:+8.2f} exit={t['exit']:<11} peak={t['peak_pct'] and round(t['peak_pct'],1)} {gb}")

print()
print("=== GIVEBACK TRAIL_LIVE (peak_pct - final_pct) ===")
for lane in ("C_POSTPUMP", "B_MOMENTUM"):
    gb = [t["giveback"] for t in trades if t["lane"] == lane and t["exit"] == "TRAIL_LIVE" and "giveback" in t]
    if gb:
        print(f"{lane:<12} n={len(gb)} med={statistics.median(gb):.1f}% p75={sorted(gb)[int(len(gb)*0.75)]:.1f}% max={max(gb):.1f}%")

print()
print("=== TRAIL_LIVE C: berapa yang peak-nya cukup utk TP +5% tier? ===")
c_tl = [t for t in trades if t["lane"] == "C_POSTPUMP" and t["exit"] == "TRAIL_LIVE" and t["peak_pct"] is not None]
for th in (5, 10, 15, 20):
    hit = sum(1 for t in c_tl if t["peak_pct"] >= th)
    print(f"  peak >= +{th}%: {hit}/{len(c_tl)}")
