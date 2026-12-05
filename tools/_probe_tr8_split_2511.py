# TR8-spesifik: OOS split-waktu + ketahanan buang-top-3, basis net lot entry_usd
import json, os, csv, time, statistics as stx
L = r"D:/bots/trenches-playbook-bot/logs"
def _f(x):
    try:
        v = float(x); return v if v == v else None
    except Exception: return None

rows = []
with open(os.path.join(L, "regime_shadow_exit.jsonl"), encoding='utf-8') as f:
    for line in f:
        try: d = json.loads(line)
        except Exception: continue
        if d.get('rule') == 'TR8': rows.append(d)
seen, uniq = set(), []
for d in sorted(rows, key=lambda x: float(x['ts'])):
    k = (str(d.get('token16')), 'TR8', round(_f(d.get('entry_px')) or 0, 12))
    if k in seen: continue
    seen.add(k); uniq.append(d)

# entry_usd dari journal BUY (kolom entry_usd ada sejak K104)
eusd = {}
J = os.path.join(L, "regime_journal.csv")
with open(J, newline='', encoding='utf-8-sig', errors='ignore') as f:
    for r in csv.DictReader(f):
        if r.get('event_kind') != 'BUY': continue
        tok = (r.get('token') or '')[:16]
        try: eu = float(r.get('entry_usd') or 0)
        except Exception: eu = 0
        if eu > 0: eusd.setdefault(tok, []).append((float(r['ts']), eu))
def get_eusd(tok, ts):
    best = None
    for ets, eu in eusd.get(tok, []):
        if ets <= ts + 3600 and (best is None or ets > best[0]):
            best = (ets, eu)
    return best[1] if best else 1000.0

closes = {}
with open(J, newline='', encoding='utf-8-sig', errors='ignore') as f:
    for r in csv.DictReader(f):
        if r.get('event_kind') != 'SELL': continue
        ts, pct = _f(r.get('ts')), _f(r.get('outcome_pct'))
        if ts is None or pct is None: continue
        closes.setdefault((r.get('token') or '')[:16], []).append((ts, pct))

matched = []
for d in uniq:
    ts = float(d['ts']); w = _f(d.get('would_pct'))
    cand = [c for c in closes.get(d.get('token16'), []) if ts <= c[0] <= ts + 7*86400]
    if cand and w is not None:
        eu = get_eusd(d.get('token16'), ts)
        matched.append(dict(ts=ts, w=w, a=cand[0][1], usd=eu,
                            save=eu * (w - cand[0][1]) / 100.0))
matched.sort(key=lambda m: m['ts'])
n = len(matched)
cut = matched[n // 2]['ts']
def block(ms):
    if not ms: return "n=0"
    tot = sum(m['save'] for m in ms)
    win = sum(1 for m in ms if m['save'] > 0)
    med = stx.median([m['w'] - m['a'] for m in ms])
    return f"n={len(ms)} net=${tot:+.0f} menang={win}/{len(ms)} medΔ={med:+.1f}pp"
print("TR8 semua:", block(matched))
print("TRAIN:", block([m for m in matched if m['ts'] < cut]))
print("OOS  :", block([m for m in matched if m['ts'] >= cut]))
print("cut:", time.strftime('%d/%m %H:%M', time.localtime(cut)))
top = sorted(matched, key=lambda m: -m['save'])[:3]
rest = [m for m in matched if m not in top]
print("buang top-3 hemat:", block(rest))
print("regime mix: (dari journal B/S regime ambil dari jsonl tidak ada — skip)")
# breakdown OOS terakhir 5
print("\n5 TR8 terakhir:")
for m in matched[-5:]:
    print(f"  {time.strftime('%d/%m', time.localtime(m['ts']))} would {m['w']:+.1f}% actual {m['a']:+.1f}% lot ${m['usd']:.0f} hemat ${m['save']:+.0f}")
