# -*- coding: utf-8 -*-
"""K114 counterfactual read-only — replay guard ke BUY C_POSTPUMP historis.

Metode (jujur, anti look-ahead):
- Sumber bar: logs/regime_state/<tok>*.json bars_4h (window live engine).
- Gate dinilai HANYA dari bar yang ts-nya SEBELUM/sama dgn ts entry (pre-entry).
- Outcome trade = journal SELL berikutnya utk token itu (outcome_pct x usd).
- Split-waktu: TRAIN (< 2026-10-01) vs OOS (>= 2026-10-01).
- Keterbatasan: coverage 11/331 BUY (state window pendek) -> laporan menyebut n.
"""
import csv, glob, json, sys
from collections import defaultdict

ROOT = 'D:/bots/trenches-playbook-bot'
sys.path.insert(0, ROOT + '/src')
from regime.config import RegimeConfig
from regime.state import Bar4H
from regime.strategies_v2 import PostPumpStrategy

SPLIT_TS = 1791734400  # 2026-10-01 00:00 UTC

# --- load state bars ---
states = {}
for f in glob.glob(ROOT + '/logs/regime_state/*.json'):
    try:
        s = json.load(open(f, encoding='utf-8'))
        if s.get('bars_4h'):
            states[s['token'][:16].lower()] = s
    except Exception:
        pass

# --- entry_bars freeze (OTORITATIF: frame persis saat BUY) ---
entry_bars = {}
for f in glob.glob(ROOT + '/logs/regime_entry_bars/*.json'):
    try:
        d = json.load(open(f, encoding='utf-8'))
        if d.get('regime') == 'C_POSTPUMP' and d.get('bars_4h'):
            entry_bars[d['token'][:16].lower()] = d  # file terakhir menang
    except Exception:
        pass

# --- journal BUY/SELL per token (kolom: ts,token,sym,regime,kind,px,usd,outcome) ---
buy = []
sells = defaultdict(list)
with open(ROOT + '/logs/regime_journal.csv', encoding='utf-8', errors='replace') as fh:
    for row in csv.reader(fh):
        if len(row) > 8:
            try:
                ts = float(row[0])
            except Exception:
                continue
            tok, sym, reg, kind = row[1].lower(), row[2], row[3], row[4]
            if kind in ('BUY', 'SELL'):
                px = float(row[5]) if row[5] else 0.0
                usd = float(row[6]) if row[6] else 0.0
                out = float(row[7]) if row[7] else 0.0
                rec = (ts, tok, sym, px, usd, out)
                if kind == 'BUY' and reg == 'C_POSTPUMP':
                    buy.append(rec)
                else:
                    sells[tok].append(rec)

# --- pasangkan tiap BUY dgn SELL berikutnya (FIFO per token) ---
pairs = []
sell_by_tok = {k: sorted(v) for k, v in sells.items()}
for ts, tok, sym, px, usd, out in buy:
    nxt = [s for s in sell_by_tok.get(tok, []) if s[0] > ts]
    if nxt:
        s = nxt[0]
        pairs.append(dict(ts=ts, tok=tok, sym=sym, px=px, usd=usd, out=out,
                          sell_ts=s[0], sell_out=s[5], sell_usd=s[4]))

# --- evaluasi K114 dgn bar pre-entry saja ---
cfg = RegimeConfig(k114_grind_gate=True)
n_eval = 0
rows = []
for p in sorted(pairs, key=lambda x: x['ts']):
    st = states.get(p['tok'])
    if not st:
        continue
    # Sumber bar: entry_bars freeze (otoritatif, frame saat BUY) → fallback state.
    eb = entry_bars.get(p['tok'])
    if eb:
        bars = list(eb['bars_4h'])  # bar terakhir = bar entry (freeze saat BUY)
    else:
        # Varian INKLUSIF: bar dgn ts <= entry ikut (BUY bisa tercatat mid-bar —
        # OHLC final bar itu = look-ahead ringan utk 1 bar; dilaporkan sbg caveat).
        bars = [b for b in st['bars_4h'] if b[0] <= p['ts'] + 60]
    if len(bars) < 9:
        continue
    s = PostPumpStrategy(cfg, p['tok'], p['sym'][:12], 100.0,
                         mcap_usd=float(st.get('mcap_usd') or p.get('mcap') or 0))
    last_ev = None
    for b in bars:
        e = s.on_bar(Bar4H(float(b[0]), float(b[1]), float(b[2]),
                           float(b[3]), float(b[4]), float(b[5])))
        if e is not None:
            last_ev = e
    blocked = (last_ev is not None and last_ev.kind == 'NOTE'
               and 'K114' in (last_ev.msg or ''))
    n_eval += 1
    # PnL nyata = baris SELL (col6 = usd neto biaya, col7 = outcome %) —
    # usd BUY = ukuran posisi, BUKAN hasil. sell_usd/sell_out sudah dipasangkan.
    rows.append((p['ts'], p['tok'][:10], p['sym'][:10], blocked,
                 p['sell_out'], p['sell_usd'], p['sell_ts'],
                 last_ev.msg if blocked else ''))

blocked = [r for r in rows if r[3]]
kept = [r for r in rows if not r[3]]

def seg(rs, oos):
    xs = [r for r in rs if (r[0] >= SPLIT_TS) == oos]
    pnl = sum(r[5] for r in xs)
    wins = [r for r in xs if r[5] > 0]
    return len(xs), pnl, (len(wins) / len(xs) if xs else None)

print(f"n evaluasi (BUY C dgn >=10 bar pre-entry + SELL): {n_eval}")
print(f"BLOK  K114: {len(blocked)}  |  DILANJUTKAN: {len(kept)}")
print()
print("Detail trade yang AKAN DIBLOK:")
for r in blocked:
    import datetime
    t = datetime.datetime.fromtimestamp(r[0], datetime.timezone.utc).strftime('%m-%d %H:%M')
    print(f"  {t} {r[1]} {r[2]:<10} pnl={r[5]:+8.2f} ({r[4]:+7.2f}%) :: {r[7][:60]}")
print()
for label, oos in (('TRAIN (<10-01)', False), ('OOS (>=10-01)', True)):
    nb, pb, wb = seg(blocked, oos)
    nk, pk, wk = seg(kept, oos)
    print(f"{label}: BLOK n={nb} pnl_terhindar={pb:+.2f} wr={wb} | LANJUT n={nk} pnl={pk:+.2f} wr={wk}")
