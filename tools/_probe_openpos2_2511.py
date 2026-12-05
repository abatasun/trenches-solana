# Posisi open sekarang: token dgn net BUY > SELL di jurnal + regime & trail-nya
import csv
from collections import defaultdict
J = r"D:/bots/trenches-playbook-bot/logs/regime_journal.csv"
net = defaultdict(int); last_regime = {}; last_buy = {}
with open(J, newline='', encoding='utf-8-sig', errors='ignore') as f:
    for r in csv.DictReader(f):
        k = r.get('event_kind')
        t = (r.get('token') or '').strip().lower()
        if not t or k not in ('BUY', 'SELL'): continue
        net[t] += 1 if k == 'BUY' else -1
        if r.get('regime'): last_regime[t] = r['regime']
        if k == 'BUY': last_buy[t] = r
opens = [(t, n) for t, n in net.items() if n > 0]
print(f"posisi open = {len(opens)}")
for t, n in opens:
    b = last_buy.get(t, {})
    print(f"  {t[:12]} net=+{n} regime={last_regime.get(t)} entry_usd={b.get('entry_usd')} sym={b.get('symbol')} ts={b.get('ts')}")
