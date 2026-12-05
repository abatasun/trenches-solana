# K-lane: rekap harian regime_live_sol dari jurnal CSV (read-only)
import csv, datetime, statistics, sys

J = r"D:/bots/trenches-solana/logs/regime_journal.csv"
WIB = datetime.timezone(datetime.timedelta(hours=7))

rows = []
with open(J, encoding="utf-8") as f:
    r = csv.reader(f)
    for line in r:
        if not line or line[0] in ("ts", "") or not line[0].strip().replace(".", "").isdigit():
            continue
        try:
            ts = float(line[0])
        except ValueError:
            continue
        rows.append({
            "ts": ts, "mint": line[1], "sym": line[2], "regime": line[3],
            "action": line[4], "px": line[5], "pnl_usd": line[6], "pnl_pct": line[7],
            "note": line[8], "rest": line[9:],
        })

def day(ts):
    return datetime.datetime.fromtimestamp(ts, WIB).strftime("%Y-%m-%d")

buys = [x for x in rows if x["action"] == "BUY"]
sells = [x for x in rows if x["action"] == "SELL"]

def fnum(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return 0.0

def agg(sel, label):
    pn = [fnum(x["pnl_usd"]) for x in sel]
    tot = sum(pn)
    wins = [p for p in pn if p > 0]
    losses = [p for p in pn if p < 0]
    gp = sum(wins)
    gl = abs(sum(losses))
    pf = (gp / gl) if gl > 0 else float("inf")
    wr = (len(wins) / len(pn) * 100) if pn else 0.0
    return {"label": label, "n": len(pn), "sum": tot, "wr": wr, "pf": pf,
            "gp": gp, "gl": gl, "med": statistics.median(pn) if pn else 0.0}

out = []
out.append("=== REKAP HARIAN (semua SELL paired) ===")
days = {}
for x in sells:
    days.setdefault(day(x["ts"]), []).append(x)
for d in sorted(days):
    a = agg(days[d], d)
    nb = sum(1 for x in buys if day(x["ts"]) == d)
    out.append(f"{d}: BUY {nb} / SELL {a['n']} | sum ${a['sum']:+.2f} | WR {a['wr']:.0f}% | PF {a['pf']:.2f}")

out.append("")
out.append("=== 01/12 detail ===")
sel_today = [x for x in sells if day(x["ts"]) == "2026-12-01"]
buys_today = [x for x in buys if day(x["ts"]) == "2026-12-01"]
out.append(f"BUY {len(buys_today)} / SELL {len(sel_today)}")
a = agg(sel_today, "01/12")
out.append(f"sum ${a['sum']:+.2f} | WR {a['wr']:.0f}% | GP ${a['gp']:.2f} | GL ${a['gl']:.2f} | PF {a['pf']:.2f} | med ${a['med']:+.2f}")
top = sorted(sel_today, key=lambda x: fnum(x["pnl_usd"]), reverse=True)[:5]
bot = sorted(sel_today, key=lambda x: fnum(x["pnl_usd"]))[:5]
for x in top:
    out.append(f"  TOP {x['sym']:<9} {fnum(x['pnl_usd']):+8.2f}  {x['note'][:70]}")
for x in bot:
    out.append(f"  WST {x['sym']:<9} {fnum(x['pnl_usd']):+8.2f}  {x['note'][:70]}")

# open positions (BUY tanpa SELL matching mint setelahnya)
last_buy, last_sell = {}, {}
for x in rows:
    if x["action"] == "BUY":
        last_buy[x["mint"]] = x
    elif x["action"] == "SELL":
        last_sell[x["mint"]] = x
open_pos = [(m, b) for m, b in last_buy.items()
            if m not in last_sell or last_sell[m]["ts"] < b["ts"]]
out.append("")
out.append(f"=== POSISI TERBUKA (BUY tanpa SELL berikutnya): {len(open_pos)} ===")
for m, b in sorted(open_pos, key=lambda t: -t[1]["ts"])[:10]:
    out.append(f"  {b['sym']:<10} {b['regime']:<12} buy {datetime.datetime.fromtimestamp(b['ts'], WIB):%d/%H:%M}  {b['note'][:60]}")

out.append("")
out.append("=== KUMULATIF (semua SELL) ===")
ka = agg(sells, "all")
out.append(f"n={ka['n']} | sum ${ka['sum']:+.2f} | WR {ka['wr']:.1f}% | PF {ka['pf']:.2f} | GP ${ka['gp']:.2f} | GL ${ka['gl']:.2f}")
out.append(f"med hold: lihat kolom hold dgn parse terpisah (skip)")

out.append("")
out.append("=== PF ex-top-3 (kumulatif) ===")
pn_all = sorted((fnum(x["pnl_usd"]) for x in sells), reverse=True)
ex3 = pn_all[3:]
w = [p for p in ex3 if p > 0]; l = [abs(p) for p in ex3 if p < 0]
pf3 = sum(w) / sum(l) if sum(l) > 0 else float("inf")
out.append(f"ex-top3 n={len(ex3)} GP ${sum(w):.2f} GL ${sum(l):.2f} PF {pf3:.2f}")

print("\n".join(out))
