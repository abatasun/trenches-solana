# K-lane OOS fase UJI BUTA — gate desain 28-29/11 diterapkan ke 30/11-01/12
import csv, datetime
from collections import defaultdict

J = r"D:/bots/trenches-solana/logs/regime_journal.csv"
WIB = datetime.timezone(datetime.timedelta(hours=7))
DES_END = datetime.datetime(2026, 11, 30, 0, 0, tzinfo=WIB).timestamp()
OOS_START = DES_END
OOS_END = datetime.datetime(2026, 12, 2, 0, 0, tzinfo=WIB).timestamp()

rows = []
with open(J, encoding="utf-8") as f:
    for r in csv.reader(f):
        if len(r) > 32 and r[3] == "C_POSTPUMP" and r[4] in ("BUY", "SELL"):
            rows.append(r)

buys = {}
for r in rows:
    if r[4] == "BUY":
        buys.setdefault(r[1], r)

def feats(b):
    note = b[8]
    try: retrace = float(b[12])
    except (ValueError, IndexError): retrace = None
    try: mcap = float(b[14])
    except (ValueError, IndexError): mcap = None
    return retrace, mcap

def g1(t):  # blok mcap >= 400k
    return t["mcap"] is not None and t["mcap"] >= 400_000
def g1b(t):  # blok mcap >= 150k (lebar)
    return t["mcap"] is not None and t["mcap"] >= 150_000
def g2(t):  # blok retrace band [70,80)
    return t["retrace"] is not None and 70.0 <= t["retrace"] < 80.0
def g_comb(t):
    return g1(t) or g2(t)

GATES = [("G1 mcap>=400k", g1), ("G1b mcap>=150k", g1b), ("G2 retrace 70-80", g2), ("GABUNGAN G1+G2", g_comb)]

def collect(t0, t1):
    out = []
    for r in rows:
        if r[4] != "SELL":
            continue
        ts = float(r[0])
        if not (t0 <= ts < t1):
            continue
        b = buys.get(r[1])
        if not b:
            continue
        retrace, mcap = feats(b)
        out.append({"sym": r[2], "day": datetime.datetime.fromtimestamp(ts, WIB).strftime("%m-%d"),
                    "pnl": float(r[6] or 0), "retrace": retrace, "mcap": mcap, "exit": r[32]})
    return out

def rep(trades, label):
    pn = [t["pnl"] for t in trades]
    w = [p for p in pn if p > 0]
    gp, gl = sum(w), abs(sum(p for p in pn if p < 0))
    pf = gp / gl if gl else float("inf")
    wr = len(w) / len(pn) * 100 if pn else 0
    print(f"{label:<28} n={len(pn):<4} sum={sum(pn):+9.2f} WR={wr:3.0f}% PF={pf:.2f}")

design = collect(0, DES_END)
oos = collect(OOS_START, OOS_END)
print(f"=== BASELINE (semua C) ===")
rep(design, "desain 28-29/11")
rep(oos, "OOS 30/11-01/12")
print()
print(f"=== EFEK GATE di OOS (blok entry -> PnL terselamatkan) ===")
for name, fn in GATES:
    blocked = [t for t in oos if fn(t)]
    kept = [t for t in oos if not fn(t)]
    saved = sum(t["pnl"] for t in blocked)
    bw = sum(1 for t in blocked if t["pnl"] > 0)
    print(f"{name:<20} blok n={len(blocked):<3} (winner {bw}) Σ_blok={saved:+8.2f} | sisa: ", end="")
    rep(kept, "→ kept")
print()
print("=== RINCIAN blokan tiap gate (OOS) ===")
for name, fn in GATES:
    blocked = sorted((t for t in oos if fn(t)), key=lambda t: t["pnl"])
    print(f"--- {name} ---")
    for t in blocked:
        print(f"  {t['day']} {t['sym']:<10} {t['pnl']:+7.2f} retrace={t['retrace']} mcap={t['mcap'] and int(t['mcap'])} exit={t['exit']}")
print()
print("=== Sisi exit OOS (konteks, bukan entry gate) ===")
ex = defaultdict(list)
for t in oos:
    ex[t["exit"]].append(t["pnl"])
for k in sorted(ex):
    pn = ex[k]
    w = [p for p in pn if p > 0]
    gl = abs(sum(p for p in pn if p < 0))
    print(f"  {k:<12} n={len(pn):<3} sum={sum(pn):+8.2f} WR={len(w)/len(pn)*100:3.0f}% PF={sum(w)/gl if gl else float('inf'):.2f}")
