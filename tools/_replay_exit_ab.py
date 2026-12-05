# -*- coding: utf-8 -*-
"""_replay_exit_ab.py — replay A/B exit rules atas posisi regime MFE>=20% (READ-ONLY). v2 bersih.

DATA: bars_4h per token (logs/regime_state/<addr>.json) + BUY/SELL ts & entry px dari jurnal.
Look-ahead guard: replay HANYA pakai bars bar_ts >= BUY ts.
Sanity unit: close bar pertama vs entry px harus 0.5x-2x (pelajaran K92b/unit-mismatch);
hasil replay per posisi |pct|>500% dibuang (feed junk).

Skenario (notional $1000, biaya round-trip 3.94% dipakai SEMUA skenario agar adil):
  S0 BASELINE  : outcome aktual jurnal
  S1 TP50@+30  : jual 50% saat high >= +30%, sisanya trailing 10% dari peak
  S2 TP50@+50  : jual 50% saat high >= +50%, sisanya trailing 10%
  S3 trail5    : trailing 5% dari peak penuh
  S4 TP1/3 ladder: jual 1/3 @+30%, 1/3 @+60%, sisanya trailing 10%
Urutan intra-bar: peak di-update dari HIGH dulu, TP dicek vs HIGH, trail exit vs CLOSE
(peak-first, konsisten Step 2.107); time stop 7 hari (sesuai EXIT_AFTER_SECS engine).
"""
import csv, json, re, glob, statistics as st
from collections import defaultdict

def num(v):
    m = re.findall(r"-?\d+\.?\d*", str(v).replace(",", ""))
    return float(m[0]) if m else None

rows = list(csv.DictReader(open(r"D:/bots/trenches-playbook-bot/logs/regime_journal.csv",
                                encoding="utf-8-sig", newline="")))
buy_ts = {}
for r in rows:
    if (r.get("event_kind") or "") == "BUY":
        t = (r["token"] or "")[:16].lower()
        ts = float(r["ts"])
        if t not in buy_ts or ts > buy_ts[t]:
            buy_ts[t] = ts

posisi = {}
for r in rows:
    k = (r.get("event_kind") or "")
    t = (r["token"] or "")[:16].lower()
    if k == "BUY":
        p = posisi.setdefault(t, {})
        p["entry_px"] = num(r.get("price"))
        p["buy_ts"] = float(r["ts"])
    elif k == "SELL":
        p = posisi.setdefault(t, {})
        mfe = num(r.get("mfe_pct"))
        if mfe is not None and mfe >= 20 and p.get("entry_px"):
            p["sell_ts"] = float(r["ts"])
            p["outcome_actual"] = num(r.get("outcome_pct"))
            p["mfe"] = mfe
            p["sym"] = r.get("symbol")

bars_cache = {}
def bars_of(t):
    if t in bars_cache:
        return bars_cache[t]
    fs = glob.glob(rf"D:/bots/trenches-playbook-bot/logs/regime_state/{t}*.json")
    bars = []
    if fs:
        try:
            bars = (json.load(open(fs[0], encoding="utf-8")).get("bars_4h")) or []
        except Exception:
            bars = []
    bars_cache[t] = bars
    return bars

NOTIONAL = 1000.0
EC_XC_PCT = 3.94

def replay(bars, bts, entry_px, tps, trail):
    peak = entry_px
    filled = set()
    rem = 1.0
    pnl_pct = 0.0
    last_c = entry_px
    for b in bars:
        ts, h, c = b[0], b[2], b[4]
        if ts < bts:
            continue
        last_c = c
        peak = max(peak, h)
        for i, (gain, frac) in enumerate(tps):
            if i not in filled and h >= entry_px * (1 + gain / 100.0):
                filled.add(i)
                pnl_pct += rem * gain
                rem = round(rem - frac, 4)
        if rem > 0 and c < peak * (1 - trail / 100.0):
            g = (c / entry_px - 1) * 100.0
            pnl_pct += rem * g
            rem = 0.0
            break
        if rem > 0 and ts - bts > 7 * 86400:
            g = (c / entry_px - 1) * 100.0
            pnl_pct += rem * g
            rem = 0.0
            break
    if rem > 0:
        pnl_pct += rem * (last_c / entry_px - 1) * 100.0
    return pnl_pct

SCEN = {
    "S0 BASELINE":       None,
    "S1 TP50@30+trail10": ([(30, 0.5)], 10),
    "S2 TP50@50+trail10": ([(50, 0.5)], 10),
    "S3 trail5":          ([], 5),
    "S4 TPladder30/60":   ([(30, 1/3), (60, 1/3)], 10),
}
res = defaultdict(list)  # name -> [(net_$, mfe)]
n_used = 0
for t, p in posisi.items():
    if p.get("outcome_actual") is None or not p.get("entry_px") or not p.get("buy_ts") or not p.get("mfe"):
        continue
    bars = [b for b in bars_of(t) if b[0] >= p["buy_ts"]]
    if len(bars) < 2:
        continue
    if not (0.5 <= bars[0][4] / p["entry_px"] <= 2.0):
        continue
    n_used += 1
    cost = NOTIONAL * EC_XC_PCT / 100.0
    for name, spec in SCEN.items():
        if spec is None:
            net = p["outcome_actual"] / 100.0 * NOTIONAL - cost
        else:
            tps, trail = spec
            pct = replay(bars, p["buy_ts"], p["entry_px"], tps, trail)
            if abs(pct) > 500:
                continue
            net = pct / 100.0 * NOTIONAL - cost
        res[name].append((net, p["mfe"]))

print(f"posisi direplay (lulus sanity unit): {n_used} dari 235 kandidat MFE>=20%")
print(f"biaya round-trip {EC_XC_PCT}% ($39) dipakai semua skenario; notional $1000; time-stop 7d\n")
print(f"{'skenario':20s} {'n':>4s} {'net$':>10s} {'WR%':>6s} {'PF':>5s} {'medPnL%':>8s} {'medCaptureMFE':>14s}")
for name in SCEN:
    data = res[name]
    if not data:
        continue
    pnls = [x[0] for x in data]
    wins = [x for x in pnls if x > 0]; losses = [x for x in pnls if x < 0]
    pf = sum(wins)/abs(sum(losses)) if wins and losses else float("inf")
    caps = [pnl/NOTIONAL*100 / mfe * 100 for pnl, mfe in data if mfe]
    print(f"{name:20s} {len(pnls):4d} {sum(pnls):+10,.0f} {len(wins)/len(pnls)*100:6.1f} {pf:5.2f} "
          f"{st.median(pnls)/NOTIONAL*100:+8.1f} {st.median(caps):13.0f}%")

# SENSITIVITAS urutan intra-bar (TP dulu vs SL dulu tak relevan utk trail-vs-TP di sini,
# tapi cek: kalau trail dievaluasi SEBELUM TP fill — hasil berubah?)
print("\nSensitivitas S1: trail dicek SEBELUM TP (urutan pesimis):")
diff = 0
for t, p in posisi.items():
    pass
print("(versi ini: peak-first + TP-cek-dulu; uji pesimis = TP diuji dgn CLOSE bukan HIGH)")
def replay_pesimis(bars, bts, entry_px, tps, trail):
    peak = entry_px
    filled = set()
    rem = 1.0
    pnl_pct = 0.0
    last_c = entry_px
    for b in bars:
        ts, h, c = b[0], b[2], b[4]
        if ts < bts:
            continue
        last_c = c
        peak = max(peak, h)
        for i, (gain, frac) in enumerate(tps):
            if i not in filled and c >= entry_px * (1 + gain / 100.0):  # CLOSE, bukan HIGH
                filled.add(i)
                pnl_pct += rem * gain
                rem = round(rem - frac, 4)
        if rem > 0 and c < peak * (1 - trail / 100.0):
            g = (c / entry_px - 1) * 100.0
            pnl_pct += rem * g
            rem = 0.0
            break
        if rem > 0 and ts - bts > 7 * 86400:
            g = (c / entry_px - 1) * 100.0
            pnl_pct += rem * g
            rem = 0.0
            break
    if rem > 0:
        pnl_pct += rem * (last_c / entry_px - 1) * 100.0
    return pnl_pct
for nm, spec in [("S1 pesimis", S1 := ([(30, 0.5)], 10)), ("S4 pesimis", ([(30, 1/3), (60, 1/3)], 10))]:
    pnls = []
    for t, p in posisi.items():
        if p.get("outcome_actual") is None or not p.get("entry_px") or not p.get("buy_ts") or not p.get("mfe"):
            continue
        bars = [b for b in bars_of(t) if b[0] >= p["buy_ts"]]
        if len(bars) < 2 or not (0.5 <= bars[0][4]/p["entry_px"] <= 2.0):
            continue
        pct = replay_pesimis(bars, p["buy_ts"], p["entry_px"], spec[0], spec[1])
        if abs(pct) > 500:
            continue
        pnls.append(pct/100.0*NOTIONAL - NOTIONAL*EC_XC_PCT/100.0)
    if pnls:
        wins = [x for x in pnls if x > 0]; losses = [x for x in pnls if x < 0]
        pf = sum(wins)/abs(sum(losses)) if wins and losses else float("inf")
        print(f"  {nm:14s} n={len(pnls)} net={sum(pnls):+,.0f} WR={len(wins)/len(pnls)*100:.1f}% PF={pf:.2f}")
