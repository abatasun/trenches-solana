# -*- coding: utf-8 -*-
"""_probe_ddiag_0411.py — kenapa lane D melemah? (read-only, sidecar-aware)
Era A = SELL D sebelum 01/11 (patch K129) vs Era B = window bukti 29/10-01/11 + 7d terakhir.
Diagnosa per resep skill: biaya, capture ratio, give-back, entry-quality (mcap/vol), trailing identity."""
import csv, sys, re, statistics as st
from datetime import datetime, timezone, timedelta

WIB = timezone(timedelta(hours=7))
sys.path.insert(0, "tools")
from journal_sidecar import load_corrections, usd_real

corr = load_corrections("logs/regime_journal_corrections.csv")
rows = list(csv.DictReader(open("logs/regime_journal.csv", encoding="utf-8-sig", errors="ignore")))
now = max(int(float(r["ts"])) for r in rows if r.get("ts"))

def num(v):
    m = re.findall(r"-?\d+\.?\d*", str(v or "").replace(",", ""))
    return float(m[0]) if m else None

# era split: K129 patch ts = 01/11 ~05:00 WIB; pakai 30/10 00:00 WIB utk window bukti (29/10-01/11)
K129_W = datetime(2026, 10, 29, 0, 0, tzinfo=WIB).timestamp()
K129_E = datetime(2026, 11, 1, 6, 0, tzinfo=WIB).timestamp()

sells = []
for r in rows:
    if (r.get("event_kind") or "") != "SELL" or (r.get("regime") or "") != "D_MIGRATED":
        continue
    ts = int(float(r["ts"]))
    tok = (r.get("token") or "")[:16].lower()
    u = num(r.get("usd")); u2 = usd_real(corr, r.get("ts"), tok, u or 0.0)
    if not u2:
        continue
    pct = num(r.get("outcome_pct")) or 0.0
    mfe = num(r.get("mfe_pct"))
    ec = num(r.get("entry_cost_pct")); xc = num(r.get("exit_cost_pct"))
    mc = num(r.get("mcap_usd")); vr = num(r.get("vol_ratio"))
    hd = num(r.get("holders_delta")); hold = num(r.get("bars_to_mfe"))
    sells.append(dict(ts=ts, tok=tok, usd=u2, pct=pct, mfe=mfe, ec=ec, xc=xc, mc=mc, vr=vr, hd=hd, hold=hold))

def era(s):
    return "WIN-29/10-01/11" if K129_W <= s["ts"] < K129_E else ("SEBELUM (pre-29/10)" if s["ts"] < K129_W else "PASCA-01/11")

def stat(sl, label):
    if not sl:
        print(f"\n{label}: n=0"); return
    pnl = [s["usd"] for s in sl]
    wins = [x for x in pnl if x > 0]; losses = [x for x in pnl if x < 0]
    wr = len(wins)/len(pnl)*100 if pnl else 0
    pf = (sum(wins)/abs(sum(losses))) if losses and wins else float("inf")
    cost = [(s["ec"] or 1.75) + (s["xc"] or 1.75) for s in sl]
    lot = lambda s: abs(s["usd"])/max(abs(s["pct"]), 0.01)*100
    costs_usd = [lot(s)*c/100 for s, c in zip(sl, cost)]
    mfes = [s["mfe"] for s in sl if s["mfe"] is not None and 0 < s["mfe"] < 500]
    cr = [s["pct"]/s["mfe"]*100 for s in sl if s["mfe"] and s["mfe"] > 0 and s["pct"] > 0]
    gb = [s for s in sl if s["mfe"] and s["mfe"] >= 10 and s["pct"] < 0]
    mcap_ok = [s for s in sl if s["mc"]]
    small = [s for s in mcap_ok if s["mc"] < 200_000]; big = [s for s in mcap_ok if s["mc"] >= 1_000_000]
    print(f"\n{label}: n={len(sl)} WR={wr:.0f}% PF={pf:.2f} net={sum(pnl):+,.0f} | biaya/close med={st.median(cost):.2f}% (~${st.median(costs_usd):,.0f})")
    print(f"  pct med={st.median([s['pct'] for s in sl]):+.2f} | MFE med={st.median(mfes):+.2f}% (n={len(mfes)})" if mfes else "  MFE n/a")
    print(f"  capture ratio med (win)={st.median(cr):.0f}% (n={len(cr)})" if cr else "  capture n/a")
    print(f"  give-back: loser MFE>=10% = {len(gb)}/{len([x for x in sl if x['pct']<0])}")
    if small: print(f"  mcap<200k: n={len(small)} WR={sum(1 for s in small if s['usd']>0)/len(small)*100:.0f}% net={sum(s['usd'] for s in small):+,.0f}")
    if big: print(f"  mcap>=1M : n={len(big)} WR={sum(1 for s in big if s['usd']>0)/len(big)*100:.0f}% net={sum(s['usd'] for s in big):+,.0f}")
    tr = [s for s in sl if s["vr"] is not None and s["vr"] < 1]
    print(f"  vol_ratio<1 saat entry: {len(tr)}/{len([s for s in sl if s['vr'] is not None])}")

print("=== D_MIGRATED per era ===")
stat([s for s in sells if era(s) == "SEBELUM (pre-29/10)"], "ERA A: sebelum 29/10")
stat([s for s in sells if era(s) == "WIN-29/10-01/11"], "ERA B: window bukti K129 29/10-01/11")
stat([s for s in sells if era(s) == "PASCA-01/11"], "ERA C: pasca-K129 (exit-only, sisa posisi)")

# deteksi per token di era B (apa yang beda dari era A?)
print("\n=== era B detail per close ===")
for s in sorted([x for x in sells if era(x) == "WIN-29/10-01/11"], key=lambda x: x["ts"]):
    d = datetime.fromtimestamp(s["ts"], tz=WIB)
    mc_s = f"{s['mc']/1e6:.1f}M" if s["mc"] else "?"
    print(f"  {d:%d/%m %H:%M} {s['tok'][:12]} {s['usd']:>+8,.2f} pct={s['pct']:+.2f} mfe={s['mfe']} mcap={mc_s} vr={s['vr']} hold={s['hold']}")

# NOTE →D: dari regime mana asalnya, era A vs B (apakah kualitas migrasi berubah?)
print("\n=== kualitas deteksi →D: mcap kandidat (NOTE) per era ===")
for label, lo, hi in [("A pre-29/10", 0, K129_W), ("B 29/10-01/11", K129_W, K129_E), ("C pasca-01/11", K129_E, now+1)]:
    ms = [num(r.get("mcap_usd")) for r in rows if (r.get("event_kind") or "") == "NOTE"
          and "→D_MIGRATED" in (r.get("msg") or "") and lo <= int(float(r["ts"])) < hi and num(r.get("mcap_usd"))]
    if ms:
        print(f"  {label}: n={len(ms)} mcap med={st.median(ms)/1e6:.1f}M p25={sorted(ms)[len(ms)//4]/1e6:.1f}M")
    else:
        print(f"  {label}: n=0")
