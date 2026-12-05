"""Statistik resmi regime journal: mentah vs bersih (sidecar-aware). Read-only.
Pakai: python tools/clean_stats3.py
Sumber tunggal kebenaran = logs/regime_journal.csv; karantina = logs/regime_journal_corrections.csv
"""
import csv, datetime as dt, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
J = os.path.join(ROOT, 'logs', 'regime_journal.csv')
C = os.path.join(ROOT, 'logs', 'regime_journal_corrections.csv')
F = lambda x: (float(x) if x not in (None, '') else None)


def load():
    rows = list(csv.DictReader(open(J, encoding='utf-8-sig')))
    corr = []
    if os.path.exists(C):
        corr = [r for r in csv.DictReader(open(C, encoding='utf-8-sig')) if (r.get('kind') or '') == 'SELL']
    drop = {(r['ts'].strip(), r['token'].strip()) for r in corr}
    S = []
    for r in rows:
        k = (r.get('event_kind') or '').upper()
        if k.startswith('SELL') and F(r.get('usd')) is not None:
            S.append(dict(ts=int(r['ts']), tok=r['token'], sym=r['symbol'], usd=F(r['usd'])))
    keep = [r for r in S if (str(r['ts']), r['tok']) not in drop]
    return S, keep, corr


def stat(rs, lab):
    n = len(rs)
    if not n:
        print(f"  {lab:30s} n=0"); return
    s = sum(r['usd'] for r in rs)
    w = sum(r['usd'] for r in rs if r['usd'] > 0)
    l = -sum(r['usd'] for r in rs if r['usd'] < 0)
    hit = 100 * sum(1 for r in rs if r['usd'] > 0) / n
    print(f"  {lab:30s} n={n:4d}  Σ={s:>13,.2f}  PF={(w/l if l else 99):5.2f}  hit={hit:5.1f}%")


def main():
    S, keep, corr = load()
    OKT = dt.datetime(2026, 10, 1).timestamp()
    m = lambda rs: [r for r in rs]
    print(f"jurnal SELL={len(S)} | karantina sidecar={len(corr)} baris")
    for r in corr:
        print(f"   DIBUANG ts={r['ts']} {r.get('symbol','')[:11]:11s} usd_as_written={r['usd_as_written']:>12}  {r['reason'][:52]}")
    print("\n== MENTAH (jurnal apa adanya) ==")
    stat(m(S), "all-time")
    stat([r for r in S if r['ts'] < OKT], "Sep")
    stat([r for r in S if r['ts'] >= OKT], "Okt")
    print("\n== BERSIH (sidecar dibuang) ==")
    stat(m(keep), "all-time")
    stat([r for r in keep if r['ts'] < OKT], "Sep")
    stat([r for r in keep if r['ts'] >= OKT], "Okt")


if __name__ == '__main__':
    main()
