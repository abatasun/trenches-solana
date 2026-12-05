# Status 3 prasyarat K173 (promosi TR8 lane D):
# P1: K159c fix terverifikasi >= 3 BUY baru (jsonl ind_entry/vr terisi)
# P2: backlog K158-K172 commit (working tree — sudah kelihatan: masih kotor)
# P3: NOMFE outlier-check terpisah
import json, os, time, csv

L = r"D:/bots/trenches-playbook-bot/logs"
print("== P1: jsonl entry shadow (K159c) ==")
for name in ("regime_shadow_ind_entry.jsonl", "regime_shadow_ind_exit.jsonl", "regime_shadow_bs_entry.jsonl"):
    p = os.path.join(L, name)
    if not os.path.exists(p):
        print(f"{name}: TIDAK ADA"); continue
    n = 0; last_ts = None
    with open(p, encoding='utf-8', errors='ignore') as f:
        for line in f:
            if line.strip():
                n += 1
                try: last_ts = json.loads(line).get('ts', last_ts)
                except Exception: pass
    age = f"{(time.time()-last_ts)/3600:.0f}j lalu" if last_ts else "?"
    print(f"{name}: {n} baris, terakhir {age}")

print("\n== P3: NOMFE outlier-check — draf di notes K173, cek apakah sudah dieksekusi ==")
docs = r"D:/bots/trenches-playbook-bot/docs"
for f_ in sorted(os.listdir(docs)):
    if 'nomfe' in f_.lower():
        print("file:", f_)

# NOMFE medΔ hitung ulang cepat dari jsonl trigger + journal
SHADOW = os.path.join(L, "regime_shadow_exit.jsonl")
J = os.path.join(L, "regime_journal.csv")
def _f(x):
    try:
        v = float(x); return v if v == v else None
    except Exception: return None
rows = []
with open(SHADOW, encoding='utf-8') as f:
    for line in f:
        try: d = json.loads(line)
        except Exception: continue
        if d.get('rule') == 'NOMFE': rows.append(d)
# dedupe (sama seperti report)
seen, uniq = set(), []
for d in sorted(rows, key=lambda x: float(x['ts'])):
    k = (str(d.get('token16')), 'NOMFE', round(_f(d.get('entry_px')) or 0, 12))
    if k in seen: continue
    seen.add(k); uniq.append(d)
closes = {}
with open(J, newline='', encoding='utf-8-sig', errors='ignore') as f:
    for r in csv.DictReader(f):
        if r.get('event_kind') != 'SELL': continue
        ts, pct = _f(r.get('ts')), _f(r.get('outcome_pct'))
        if ts is None or pct is None: continue
        closes.setdefault((r.get('token') or '')[:16], []).append((ts, pct))
import statistics as stx
deltas = []
for d in uniq:
    ts = float(d['ts']); w = _f(d.get('would_pct'))
    cand = [c for c in closes.get(d.get('token16'), []) if ts <= c[0] <= ts + 7*86400]
    if cand and w is not None:
        deltas.append((cand[0][1] - w, d.get('ts'), d.get('symbol')))
deltas.sort()
n = len(deltas)
if n:
    med = stx.median([x[0] for x in deltas])
    print(f"\nNOMFE matched n={n} medDelta(actual-shadow)={med:+.2f}pp")
    print("outlier terburuk (actual jauh lebih baik dr bayangan):")
    for d0, ts, sym in deltas[:5]:
        print(f"  {sym}: {d0:+.1f}pp @ {time.strftime('%d/%m', time.localtime(ts))}")
    print("outlier terbaik:")
    for d0, ts, sym in deltas[-5:]:
        print(f"  {sym}: {d0:+.1f}pp @ {time.strftime('%d/%m', time.localtime(ts))}")
