"""stale_bar_audit.py — READ-ONLY: cari bukti exit dipicu BAR BASI.

Hipotesis: fallback `bar_src='prev'` (engine.py:1368-1370) memberi bars lama;
exit TP/SL/trailing memakai `bars_4h[-1]` TANPA gate deviasi live (K9b hanya utk entry)
→ high bar lama (harga saat token masih mahal) memicu exit palsu, fill = harga live.

Bukti per trade: ada bar DI LUAR jendela posisi dgn high/entry ~= 1+mfe/100,
                  sementara high maks DI DALAM jendela jauh lebih kecil.
"""
import csv, json, os

J = "D:/bots/trenches-playbook-bot/logs/regime_journal.csv"
D = "D:/bots/trenches-playbook-bot/logs/regime_state/"


def f(x):
    try:
        return float(x)
    except Exception:
        return 0.0


def main():
    rows = list(csv.DictReader(open(J, encoding="utf-8-sig")))
    states = {x[:16].lower(): x for x in os.listdir(D) if x.endswith(".json")}
    last_buy, res = {}, []
    for r in rows:
        t = r["token"][:16].lower()
        if r["event_kind"] == "BUY":
            last_buy[t] = r
        elif r["event_kind"] == "SELL" and t in last_buy:
            b = last_buy[t]
            ent, mfe = f(b["price"]), f(r["mfe_pct"])
            if ent <= 0 or mfe <= 0:
                continue
            fn = states.get(t)
            if not fn:
                continue
            try:
                j = json.load(open(D + fn, encoding="utf-8"))
            except Exception:
                continue
            t0, t1 = int(b["ts"]), int(r["ts"])
            inw, outw, match = 0.0, 0.0, None
            for bar in (j.get("bars_4h") or []):
                if any(v is None for v in bar[:5]):
                    continue
                pct = (bar[2] / ent - 1) * 100
                if t0 - 14400 <= bar[0] <= t1:
                    inw = max(inw, pct)
                else:
                    outw = max(outw, pct)
                    if abs(pct - mfe) <= 3:
                        match = bar[0]
            res.append((r["token"][:10], r["symbol"][:9], mfe, inw, outw, match,
                        f(r["outcome_pct"]), str(r["msg"])[:22]))
    flag = [x for x in res if x[5] and x[3] < x[2] - 15]
    print("trade diperiksa: %d | INDikasi bar basi: %d" % (len(res), len(flag)))
    tot = sum(x[6] for x in flag)
    print("total PnL dari trade ber-flag: $%.0f (n=%d)" % (tot, len(flag)))
    print("%-11s %-9s %8s %8s %8s  %-12s %8s %s" %
          ("token", "symbol", "mfe_rec", "mfe_win", "mfe_out", "bar_match", "fill%", "msg"))
    for x in sorted(flag, key=lambda y: -abs(y[2] - y[3]))[:12]:
        print("%-11s %-9s %8.1f %8.1f %8.1f  %-12s %8.2f %s" %
              (x[0], x[1], x[2], x[3], x[4], x[5] or "-", x[6], x[7]))


main()
