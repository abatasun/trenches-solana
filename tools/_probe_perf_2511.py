# Probe performa engine regime 4663 — read-only, parse regime_journal.csv
# Metodologi = eval resmi 17/11: FIFO matched BUY->SELL per token, outcome = outcome_pct
import csv, json, time, sys
from collections import defaultdict, deque

J = r"D:/bots/trenches-playbook-bot/logs/regime_journal.csv"
NOW = time.time()

rows = []
with open(J, newline='', encoding='utf-8') as f:
    for r in csv.DictReader(f):
        try:
            r['_ts'] = int(float(r['ts']))
        except Exception:
            continue
        rows.append(r)

def fifo_pairs(rs):
    """Match BUY->SELL FIFO per token; outcome dari outcome_pct baris SELL (fallback hitung)."""
    queues = defaultdict(deque)
    pairs = []  # (ts_buy, ts_sell, outcome_pct, usd_buy)
    for r in rs:  # asumsi file urut ts
        k = r['event_kind'].upper()
        tok = r['token']
        if k == 'BUY':
            try: usd = float(r['usd'] or 0)
            except Exception: usd = 0.0
            queues[tok].append((r['_ts'], usd))
        elif k in ('SELL', 'EXIT') and queues[tok]:
            ob = r['outcome_pct']
            try: oc = float(ob) if ob not in ('', None) else None
            except Exception: oc = None
            ts_b, usd_b = queues[tok].popleft()
            pairs.append((ts_b, r['_ts'], oc, usd_b))
    return pairs

def stats(pairs, lo, hi):
    sel = [p for p in pairs if lo <= p[1] < hi]
    outs = [p[2] for p in sel if p[2] is not None]
    n = len(sel)
    if not outs:
        return dict(n=n, wr=None, pf=None, avg=None, sum_usd=None)
    wins = [o for o in outs if o > 0]
    losses = [o for o in outs if o <= 0]
    gp = sum(wins); gl = abs(sum(losses))
    pf = (gp / gl) if gl > 0 else None
    wr = 100.0 * len(wins) / len(outs)
    avg = sum(outs) / len(outs)
    sum_usd = sum((p[3] or 0) * (p[2] / 100.0) for p in sel if p[2] is not None)
    return dict(n=n, wr=round(wr, 1), pf=round(pf, 2) if pf else None, avg=round(avg, 2), sum_usd=round(sum_usd, 0))

pairs = fifo_pairs(rows)
print(f"TOTAL rows={len(rows)} BUY={sum(1 for r in rows if r['event_kind'].upper()=='BUY')} SELL={sum(1 for r in rows if r['event_kind'].upper() in ('SELL','EXIT'))} pairs={len(pairs)}")
print(f"JOURNAL span: {time.strftime('%d/%m %H:%M', time.localtime(rows[0]['_ts']))} -> {time.strftime('%d/%m %H:%M', time.localtime(rows[-1]['_ts']))} UTC Lokal? (localtime)")
print(f"Last row age: {round((NOW - rows[-1]['_ts'])/60, 1)} menit lalu")

now_d = NOW
for label, days in [("7 hari", 7), ("14 hari", 14), ("30 hari", 30), ("90 hari", 90)]:
    print(f"{label}: {json.dumps(stats(pairs, now_d - days*86400, now_d + 3600))}")

# evaluasi penuh utk pembanding dgn eval 17/11
print(f"ALL: {json.dumps(stats(pairs, 0, now_d + 3600))}")

# Liveness: BUY & baris per hari, 14 hari terakhir
per_day_rows = defaultdict(int); per_day_buy = defaultdict(int)
for r in rows:
    d = time.strftime('%d/%m', time.localtime(r['_ts']))
    per_day_rows[d] += 1
    if r['event_kind'].upper() == 'BUY':
        per_day_buy[d] += 1
print("\n-- 14 hari terakhir: baris/BUY per hari --")
seen = sorted(set(list(per_day_rows.keys())[-14:]))
for d in seen:
    print(f"{d}: rows={per_day_rows[d]} BUY={per_day_buy[d]}")

# SKIP reasons 7 hari
skip_reasons = defaultdict(int)
for r in rows:
    if r['_ts'] >= now_d - 7*86400 and r['event_kind'].upper() == 'NOTE':
        m = r['msg'] or ''
        key = m.split(':')[0][:60] if m else '?'
        skip_reasons[key] += 1
print("\n-- NOTE/SKIP 7 hari (top 8) --")
for k, v in sorted(skip_reasons.items(), key=lambda x: -x[1])[:8]:
    print(f"{v:5d}  {k}")

# BUY 30 hari: regime mix + exit_reason
buy30 = [p for p in pairs if p[1] is None and False]
regime_buy = defaultdict(int)
for r in rows:
    if r['event_kind'].upper() == 'BUY' and r['_ts'] >= now_d - 30*86400:
        regime_buy[r['regime']] += 1
print("\n-- BUY 30 hari per regime --")
for k, v in sorted(regime_buy.items(), key=lambda x: -x[1]):
    print(f"{v:5d}  {k}")

exr = defaultdict(int)
for r in rows:
    if r['event_kind'].upper() in ('SELL', 'EXIT') and r['_ts'] >= now_d - 30*86400:
        exr[(r['exit_reason'] or '?')[:40]] += 1
print("\n-- exit_reason 30 hari --")
for k, v in sorted(exr.items(), key=lambda x: -x[1])[:10]:
    print(f"{v:5d}  {k}")

# outcome terbaru: 20 pasangan terakhir dgn outcome
recent = [p for p in pairs if p[2] is not None][-20:]
print("\n-- 20 pasangan closed terakhir (ts_sell, outcome%) --")
for p in recent:
    print(f"{time.strftime('%d/%m %H:%M', time.localtime(p[1]))}  {p[2]:+.2f}%  lot=${p[3]:.0f}")
