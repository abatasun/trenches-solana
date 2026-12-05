import csv,json,glob,os,time
from collections import defaultdict
now=time.time(); B='logs/'
OA="""UP 0.00002068 27.6 -2.3
ROBIN 0.00043671 11.4 13.1
FATCOIN 0.00038954 6.0 -0.3
FABLE 0.00001227 4.6 1.7
GOOGL[SM] 348.8582 11.9 0.4
AI 0.09416765 8.2 -1.5
CAP 0.00001615 11.4 0.7
Fly 0.00001333 57.6 9.5
Jacob 0.00007304 5.6 5.8
SI 0.00002817 5.1 -5.7
WIF 0.00078753 11.7 8.0
CLAWNCH 0.00010391 11.2 18.3
BLAST 0.00003820 9.8 5.4
SW 0.00002097 4.9 16.5
musebook 0.00002147 5.3 -11.2
WAIFU 0.00003902 5.4 -0.8
musegram 0.00000057 9.7 1.2
LM 0.00005869 4.6 -3.6
NOTE 0.06283378 5.4 12.4
PRIORS 0.00432330 5.2 5.4
QSTRAT 0.00015735 11.3 -3.2
POTATCHI 0.00030918 4.8 -2.1"""
CL="""0x94641b 4.7 -14.3
0x624951 5.1 -13.1
0x9161cd 2.4 -23.3
0xf2ed00 2.7 -8.7
0xb83fc6 7.6 -14.8
0x385f4f 2.3 23515.4
0x9de495 3.8 -15.1
0xd79eb5 3.0 34.3
0xee9a89 36.9 -14.1
0xd6fde6 33.2 -17.8
0x1cdb28 4.3 -16.1
0xaa5751 2.4 21.2
0x4da391 17.8 65.4
0xa01bc5 40.5 -3.1
0x4a72b9 30.3 -13.6"""
R=list(csv.DictReader(open(B+'regime_journal.csv',encoding='utf-8-sig')))
t16=lambda r:str(r.get('token') or '')[:16].lower()
pp=lambda leaf:'ok' if leaf else 'FAIL'
st={}
for f in glob.glob(B+'regime_state/*.json'):
    try:d=json.load(open(f,encoding='utf-8'))
    except:continue
    if d.get('strategy_pos'):st[d.get('symbol')]=(d,d['strategy_pos'])
pxc=json.load(open('D:/regime-tg-bot/state/px_cache.json',encoding='utf-8'));pxc=pxc.get('px',pxc)
buys=defaultdict(list)
for r in R:
    if r['event_kind']=='BUY':buys[t16(r)].append(float(r['ts']))
S=[r for r in R if r['event_kind']=='SELL']
off=None;ok=0
print('OPEN: sym | px_match trig_match bars_match age_raw age_claim dAge pct_claim pct_live')
for ln in OA.strip().split('\n'):
    s,e,a,pcs=ln.split() ; e=float(e);a=float(a);pcs=float(pcs)
    k=[x for x in st if x==s or x.startswith(s+'[')]
    d,p=st[k[0]];tok=str(d['token']);ts=float(p['ts'])
    aj=(now-max(buys[tok[:16].lower()]))/3600
    trg=float(p['trail_peak'])*(1-float(p.get('trail_pct') or .2))
    m1='ok' if abs(float(p['price'])-e)/max(e,1e-30)<0.02 else 'X'
    m2='ok' if abs(trg-float(p['trail_peak'])*0.8)/max(trg,1e-30)<0.001 else 'X'
    q=pxc.get(tok.lower()) or {}
    live=(float(q.get('px') or 0)/float(p['price'])-1)*100 if q else None
    ok+= (m1=='ok')+(m2=='ok');off=aj-a if off is None else off
    print(f"{s[:9]:9} {m1:3} peakX0.8 {m2:3} bars {p['bars']}/{p['max_bars']:2} {aj:6.1f} {a:6.1f} {aj-a:+5.2f} {pcs:6.1f} {'-' if live is None else format(live,'.2f')}")
print('offset jam-report (konstan 0.2 = laporan dibuat 12 mnt lalu): lihat kolom dAge')
print()
print('CLOSES: tok | pct_raw pct_claim | usd_raw hold_raw hold_claim | corr')
h1=lambda l:'ok' if abs(float(l.split()[-1])-0)<0.06 else 'X'
for i,ln in enumerate(CL.strip().split('\n')):
    t,h,pcs=ln.split();h=float(h);pcs=float(pcs);r=S[-1-i]
    u=float(r['usd']);ts=float(r['ts'])
    pv=[b for b in buys[t16(r)] if b<ts]
    hold=(ts-max(pv))/3600 if pv else -1
    corr={}
    for c in open(B+'regime_journal_corrections.csv',encoding='utf-8-sig').readlines()[1:]:
        f2=c.split(',');corr[f2[3][:16].lower()]=(f2[6],f2[7])
    cc=corr.get(t16(r))
    print(f"{i+1:2} {t} pct {u/10:9.1f} vs {pcs:9.1f} {'ok' if abs(u/10-pcs)<0.06 else 'X'} usd {u:11.2f} hold {hold:5.2f} vs {h:5.1f} {'ok' if abs(hold-h)<0.06 else 'X'} corr={cc}")
def hid(rows):
    by=defaultdict(list);n=0;toks=set()
    for r in rows:by[r['token']].append(r)
    for tok,evs in by.items():
        b=[e for e in evs if e['event_kind']=='BUY'];s2=[e for e in evs if e['event_kind']=='SELL']
        if not s2 or len(b)==len(s2):continue
        for x in s2:
            if any(int(e['ts'])<int(x['ts']) for e in b):n+=1;toks.add(tok)
    return n,len(toks)
print('hidden_closes full =',hid(R),'(klaim 16 close / 10 token)')
print('sells',len(S),'rows_journal',len(R))
