# -*- coding: utf-8 -*-
"""_probe_cvr_0411.py — bedah lane C vs volume ratio (read-only).
1) Sejarah: apakah C pernah punya gate vr? (grep git + docs)
2) Coverage entry_ctx vr C post-K99 + mekanisme (bars_4h>=9 di engine)
3) Counterfactual fail-closed K136-style di C: berapa entry terblokir?
4) Sample C dgn vr: performa (n kecil = tidak decidabel, disebut eksplisit)."""
import csv, sys, re, subprocess
from datetime import datetime, timezone, timedelta

WIB = timezone(timedelta(hours=7))
sys.path.insert(0, "tools")
from journal_sidecar import load_corrections, usd_real

corr = load_corrections("logs/regime_journal_corrections.csv")
rows = list(csv.DictReader(open("logs/regime_journal.csv", encoding="utf-8-sig", errors="ignore")))
K99 = datetime(2026, 10, 14, tzinfo=WIB).timestamp()

def num(v):
    m = re.findall(r"-?\d+\.?\d*", str(v or "").replace(",", ""))
    return float(m[0]) if m else None

# --- 1. sejarah: gate C pernah diuji apa saja ---
print("=== sejarah git: gate C ===")
r = subprocess.run(["git", "-C", "D:/bots/trenches-playbook-bot", "log", "--all", "--oneline", "--grep=C_POSTPUMP"],
                   capture_output=True, text=True)
print(r.stdout[-600:])
import os
docs = [f for f in os.listdir("docs") if "gate" in f.lower() or "k90" in f.lower() or "k110" in f.lower()]
print("docs gate:", docs)

# --- 2. coverage vr C ---
c_post = [r_ for r_ in rows if r_.get("event_kind") == "SELL" and r_.get("regime") == "C_POSTPUMP"
          and int(float(r_["ts"])) >= K99]
c_with = [r_ for r_ in c_post if (r_.get("vol_ratio") or "").strip()]
print(f"\n=== C SELL post-K99: n={len(c_post)}, dgn entry_ctx vr={len(c_with)} ({len(c_with)/max(len(c_post),1)*100:.0f}%) ===")

# --- 3. counterfactual fail-closed di C (K136-style) ---
blocked = [r_ for r_ in c_post if not (r_.get("vol_ratio") or "").strip()]
bl_net = sum(usd_real(corr, r_.get("ts"), (r_.get("token") or "")[:16].lower(), num(r_.get("usd")) or 0) for r_ in blocked)
print(f"fail-closed (vr kosong = blok): akan memblokir {len(blocked)}/{len(c_post)} = {len(blocked)/max(len(c_post),1)*100:.0f}% entry C, net realisasi yang dibuang = ${bl_net:+,.2f}")

# --- 4. sample C dgn vr (n kecil) ---
print("\n=== 6 sample C dgn vr (tak decidabel, tapi lihat polanya) ===")
for r_ in c_with:
    tok = (r_.get("token") or "")[:16].lower()
    u2 = usd_real(corr, r_.get("ts"), tok, num(r_.get("usd")) or 0)
    d = datetime.fromtimestamp(int(float(r_["ts"])), tz=WIB)
    mc = num(r_.get("mcap_usd"))
    print(f"  {d:%d/%m} {r_.get('symbol','?')[:10]:10s} vr={float(r_['vol_ratio']):.2f} {u2:>+8.2f} pct={num(r_.get('outcome_pct')):+.1f} mcap={mc and f'{mc/1e6:.1f}M'}")

# --- bonus: funnel BUY C post-K99 (berapa entry vs close) ---
c_buy = [r_ for r_ in rows if r_.get("event_kind") == "BUY" and r_.get("regime") == "C_POSTPUMP"
         and int(float(r_["ts"])) >= K99]
print(f"\nBUY C post-K99 = {len(c_buy)} vs SELL = {len(c_post)}")
