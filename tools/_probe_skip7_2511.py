# SKIP reason 7 HARI terakhir saja (yang di atas campur sepanjang sejarah)
import csv, time
from collections import Counter
J = r"D:/bots/trenches-playbook-bot/logs/regime_journal.csv"
NOW = time.time()
c = Counter()
buys7 = 0
with open(J, newline='', encoding='utf-8') as f:
    for r in csv.DictReader(f):
        try: ts = int(float(r['ts']))
        except Exception: continue
        if ts < NOW - 7*86400: continue
        k = r['event_kind'].upper()
        if k == 'NOTE' and 'SKIP entry' in (r['msg'] or ''):
            m = r['msg']
            reason = m.split('SKIP entry: ')[1][:55] if 'SKIP entry: ' in m else m[:55]
            c[reason] += 1
        elif k == 'BUY':
            buys7 += 1
print(f"BUY 7 hari = {buys7}")
for reason, n in c.most_common(12):
    print(f"{n:5d}  {reason}")
