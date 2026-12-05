# -*- coding: utf-8 -*-
"""_probe_bsratio_0411.py — retro-check buy/sell ratio (DexScreener txns) utk close regime terakhir.
Read-only: tarik pairs/token -> txns window (m5/m15/h1/h6/h24) SEKARANG, aproksimasi
rasio sekitar waktu entry (window h1/h6 terdekat). BIAS SURVIVORSHIP: pool mati/pool
sudah di-dexscreener NO_PAIRS tidak terwakili (dan cenderung loser) — hasil = sinyal
arah, bukan vonis."""
import csv, re, json, sys, time, urllib.request, statistics as st
from datetime import datetime, timezone, timedelta
sys.path.insert(0, "tools")
import os; os.chdir(r"D:\bots\trenches-playbook-bot")
from journal_sidecar import load_corrections, usd_real

WIB = timezone(timedelta(hours=7))
corr = load_corrections("logs/regime_journal_corrections.csv")
rows = list(csv.DictReader(open("logs/regime_journal.csv", encoding="utf-8-sig", errors="ignore")))
def num(v):
    m = re.findall(r"-?\d+\.?\d*", str(v or "").replace(",", ""))
    return float(m[0]) if m else None

# kandidat: SELL 30 hari terakhir, per token ambil entry ts (BUY terakhir sebelum SELL)
K30 = time.time() - 30*86400
last_buy, cands = {}, {}
for r in rows:
    k = r.get("event_kind"); tok = (r.get("token") or "")[:16].lower()
    ts = int(float(r["ts"]))
    if k == "BUY":
        last_buy[tok] = ts
    elif k == "SELL" and tok in last_buy:
        bts = last_buy.pop(tok)
        if ts >= K30:
            u2 = usd_real(corr, r.get("ts"), tok, num(r.get("usd")) or 0.0) or 0.0
            cands[(tok, bts)] = dict(usd=u2, sell_ts=ts, reg=r.get("regime"))
print(f"kandidat close 30d: {len(cands)}")

def fetch_txns(addr):
    url = f"https://api.dexscreener.com/latest/dex/tokens/{addr}"
    req = urllib.request.Request(url, headers={"User-Agent": "curl/8"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            j = json.loads(resp.read().decode())
        pairs = j.get("pairs") or []
        # pilih pair likuiditas terbesar
        best = max(pairs, key=lambda p: (p.get("liquidity") or {}).get("usd", 0) or 0) if pairs else None
        if not best:
            return None, "no_pairs"
        tx = best.get("txns") or {}
        liq = (best.get("liquidity") or {}).get("usd")
        return {"tx": tx, "liq": liq, "addr_full": best.get("baseToken", {}).get("address", addr)}, None
    except Exception as e:
        return None, str(e)[:60]

# resolusi full address: prefix jurnal (16 char) -> full addr dgn PREFIX-MATCH
STATE_DIR = "logs/regime_state"
FULLS = [f[:-5].lower() for f in os.listdir(STATE_DIR) if f.endswith(".json") and f.startswith("0x")]

out, no_pair, no_full = [], 0, 0
for (tok, bts), meta in list(cands.items()):
    matches = [a for a in FULLS if a.startswith(tok)]
    if not matches:
        no_full += 1
        continue
    data, err = fetch_txns(matches[0])
    if err == "no_pairs":
        no_pair += 1
        continue
    if not data:
        continue
    # aproksimasi rasio sekitar entry: pakai h1 & h6 (bisa dihitung ulang utk window sekarang —
    # CATATAN: ini rasio SEKARANG bukan saat entry utk token lama; utk close <=48j masih relevan)
    age_h = (time.time() - meta["sell_ts"])/3600
    tx = data["tx"]
    h1 = tx.get("h1") or {}; h6 = tx.get("h6") or {}
    b1, s1 = h1.get("buys", 0), h1.get("sells", 0)
    b6, s6 = h6.get("buys", 0), h6.get("sells", 0)
    r1 = b1/s1 if s1 else None
    r6 = b6/s6 if s6 else None
    out.append(dict(tok=tok, usd=meta["usd"], age_h=age_h, r1=r1, r6=r6, liq=data["liq"]))
    time.sleep(0.35)  # sopan ke DS

print(f"ter-fetch: {len(out)} | no_pairs: {no_pair} | tanpa full-addr state: {no_full}")
live = [x for x in out if x["age_h"] <= 48]  # rasio masih relevan dgn era entry
print(f"\n=== rasio h1 buy/sell (close <=48j, n={len(live)}) ===")
for lo, hi, lbl in ((0, 0.8, "<0.8 (sell-dom)"), (0.8, 1.2, "0.8-1.2"), (1.2, 1.5, "1.2-1.5"), (1.5, 99, ">=1.5 (ChatGPT gate)")):
    b = [x for x in live if x["r1"] is not None and lo <= x["r1"] < hi]
    if b:
        w = sum(1 for x in b if x["usd"] > 0)
        print(f"  {lbl:22s} n={len(b):2d} WR={w/len(b)*100:3.0f}% net={sum(x['usd'] for x in b):>+9,.2f}")
print("\n=== detail (age<=48j) ===")
for x in sorted(live, key=lambda v: -v["age_h"]):
    r1s = f"{x['r1']:.2f}" if x["r1"] is not None else "-"
    liq_s = f"{x['liq']/1000:.0f}K" if x["liq"] else "-"
    print(f"  {x['tok']} age={x['age_h']:5.1f}j r1={r1s:>5} usd={x['usd']:>+9.2f} liq={liq_s}")
