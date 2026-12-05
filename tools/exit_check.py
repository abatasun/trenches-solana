import csv, sys, os, datetime
J="logs/regime_journal.csv"; S="logs/regime_shadow_journal.csv"
RESTART=datetime.datetime(2026,10,9,16,17,16).timestamp()  # 09/10 restart
def rows(p):
    if not os.path.exists(p): return []
    with open(p,encoding="utf-8-sig",newline="") as f: return list(csv.DictReader(f))
def ts(r):
    try: return float(r.get("ts") or 0)
    except: return 0.0
print("restart_epoch=%.0f"%RESTART)
for tag,p in (("MAIN",J),("SHADOW",S)):
    rr=rows(p); post=[r for r in rr if ts(r)>=RESTART]
    sells=[r for r in post if (r.get("event_kind","") or "").upper()=="SELL"]
    b2=[r for r in rr if "B2 net" in (r.get("msg","") or "")]
    err=[r for r in post if "error" in (r.get("event_kind","") or "").lower() or "err" in (r.get("msg","") or "").lower()[:12]]
    print(f"[{tag}] total={len(rr)} post_restart={len(post)} SELL_post={len(sells)} B2tag_alltime={len(b2)} err_post={len(err)}")
    for r in sells:
        t=datetime.datetime.fromtimestamp(ts(r)).strftime("%m-%d %H:%M:%S")
        print(f"  SELL {t} {r.get('symbol')} {r.get('usd')} ({r.get('outcome_pct')}%) :: {(r.get('msg') or '')[:90]}")
    for r in b2:
        t=datetime.datetime.fromtimestamp(ts(r)).strftime("%m-%d %H:%M:%S")
        print(f"  B2TAG {t} {r.get('symbol')} :: {(r.get('msg') or '')[:110]}")
last=datetime.datetime.fromtimestamp(max(ts(r) for r in rows(J))).strftime("%m-%d %H:%M:%S")
print("journal_last_ts="+last)
