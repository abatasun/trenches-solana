# K-lane OOS: petakan kolom jurnal utk BUY/SELL C_POSTPUMP
import csv

J = r"D:/bots/trenches-solana/logs/regime_journal.csv"
with open(J, encoding="utf-8") as f:
    rows = [r for r in csv.reader(f) if len(r) > 8 and r[4] in ("BUY", "SELL")]

c_buy = next((r for r in rows if r[3] == "C_POSTPUMP" and r[4] == "BUY"), None)
c_sell = next((r for r in rows if r[3] == "C_POSTPUMP" and r[4] == "SELL"), None)

def dump(r, label):
    print(f"--- {label} ({len(r)} kolom) ---")
    for i, v in enumerate(r):
        if v not in ("", None):
            print(f"[{i:2d}] {str(v)[:110]}")

if c_buy: dump(c_buy, "contoh BUY C")
if c_sell: dump(c_sell, "contoh SELL C")
