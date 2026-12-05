# -*- coding: utf-8 -*-
"""Uji setup user (06/11): mcap >= 100k + liq >= 20k — kandidat pengganti floor K122?

Liq TIDAK dicatat di jurnal regime -> diaproksimasi dari ec & size via formula
K33 terbalik: ec = 0.3 + 2*impact ; impact% = usd/(2*liq)*100
  => liq = usd * 100 / (ec - 0.3)
Aproksimasi kasar (aba-aba), bukan liq sebenarnya -> hasil = indikasi, bukan bukti final.
"""
import csv, sys, datetime as dt
from collections import defaultdict
import statistics as st

sys.path.insert(0, 'tools')
from journal_sidecar import load_corrections, usd_real

rows = list(csv.DictReader(open('logs/regime_journal.csv', encoding='utf-8-sig')))
corr = load_corrections()
by = defaultdict(list)
for r in rows:
    by[r['token']].append(r)


def fnum(s):
    try:
        return float(s)
    except Exception:
        return None


SPLIT = dt.datetime(2026, 10, 16).timestamp()
tr = []
for tok, ev in by.items():
    bs = sorted([e for e in ev if e['event_kind'] == 'BUY'], key=lambda x: int(x['ts']))
    ss = sorted([e for e in ev if e['event_kind'] == 'SELL'], key=lambda x: int(x['ts']))
    for s in ss:
        prior = [b for b in bs if int(b['ts']) < int(s['ts'])]
        if not prior:
            continue
        b = prior[-1]
        mc = fnum(b.get('mcap_usd'))
        ec = fnum(b.get('entry_cost_pct'))
        if mc is None:
            continue
        usd = fnum(b.get('usd')) or 0.0
        liq = usd * 100.0 / (ec - 0.3) if (ec is not None and ec > 0.35 and usd > 0) else None
        tr.append({'ts': int(b['ts']), 'lane': b['regime'], 'mc': mc, 'liq': liq,
                   'vr': fnum(b.get('vol_ratio')), 'dh': fnum(b.get('holders_delta')),
                   'usd': usd_real(corr, int(s['ts']), tok, fnum(s['usd']) or 0.0)})


def agg(sel):
    if len(sel) < 5:
        return f'n={len(sel):3d} (n<5)'
    gp = sum(t['usd'] for t in sel if t['usd'] > 0)
    gl = sum(-t['usd'] for t in sel if t['usd'] <= 0)
    pf = gp / gl if gl else 99
    return f'n={len(sel):3d} PF={pf:5.2f} net={gp-gl:+8.0f}'


print('=== SETUP USER: mcap>=100k + liq>=20k (data pra-floor, mcap<500k) ===')
print('(liq = APROKSIMASI K33-terbalik dari ec&size; indikasi, bukan bukti final)')
print()
print('--- A. matriks mcap x liq ---')
for mcn, mp in [('<100k', lambda t: t['mc'] < 1e5), ('100-500k', lambda t: 1e5 <= t['mc'] < 5e5)]:
    for lqn, lp in [('liq<20k', lambda t: t['liq'] is not None and t['liq'] < 2e4),
                    ('liq>=20k', lambda t: t['liq'] is not None and t['liq'] >= 2e4),
                    ('liq>=50k', lambda t: t['liq'] is not None and t['liq'] >= 5e4),
                    ('liq n/a', lambda t: t['liq'] is None)]:
        sel = [t for t in tr if mp(t) and lp(t)]
        print(f'  mcap {mcn:8s} & {lqn:8s}: {agg(sel)}')

setup = [t for t in tr if 1e5 <= t['mc'] < 5e5 and t['liq'] is not None and t['liq'] >= 2e4]
print()
print('--- B. Setup penuh: split-waktu 16/10 ---')
print(f'  S1: {agg([t for t in setup if t["ts"] < SPLIT])}')
print(f'  S2: {agg([t for t in setup if t["ts"] >= SPLIT])}')
print()


def ok_vr(t):
    if t['lane'] == 'B_MOMENTUM':
        return t['vr'] is not None and t['vr'] >= 1.0
    if t['lane'] == 'D_MIGRATED':
        return t['vr'] is not None and t['vr'] >= 0.8
    return True


def ok_dh(t):
    return t['dh'] is None or abs(t['dh']) <= 100


print('--- C. setup + lapisan gate baru ---')
print(f'  setup saja           : {agg(setup)}')
print(f'  + vr lane            : {agg([t for t in setup if ok_vr(t)])}')
print(f'  + fomo band          : {agg([t for t in setup if ok_dh(t)])}')
ff = [t for t in setup if ok_vr(t) and ok_dh(t)]
print(f'  + vr + fomo          : {agg(ff)}')
print(f'    split S1           : {agg([t for t in ff if t["ts"] < SPLIT])}')
print(f'    split S2           : {agg([t for t in ff if t["ts"] >= SPLIT])}')
print()
# liq>=50k varian lebih ketat
setup50 = [t for t in tr if 1e5 <= t['mc'] < 5e5 and t['liq'] is not None and t['liq'] >= 5e4]
print('--- D. Varian liq>=50k ---')
print(f'  setup50              : {agg(setup50)}')
print(f'  + vr+fomo            : {agg([t for t in setup50 if ok_vr(t) and ok_dh(t)])}')
