# -*- coding: utf-8 -*-
"""_probe_bflip_0411.py — counterfactual penanganan handover B->C (ESTIMASI jurnal).
(A) exit-on-flip: keluar saat NOTE 'regime change B_MOMENTUM->C_POSTPUMP'
    (harga = close bar 4h saat itu) vs exit aktual. Lot = |usd_aktual|/|pct_aktual|*100.
(B) MFE-capture: bila trailing 10% dari MFE terisi sempurna:
    pct_trail = (1+mfe/100)*(1-0.10)-1  — bandingkan vs pct aktual.
Keduanya ESTIMASI (path-dependence diabaikan; harga flip = bar close, coarse)."""
import csv, re, sys, statistics as st
sys.path.insert(0, "tools")
import os; os.chdir(r"D:\bots\trenches-playbook-bot")
from journal_sidecar import load_corrections, usd_real
from datetime import datetime, timezone, timedelta

WIB = timezone(timedelta(hours=7))
corr = load_corrections("logs/regime_journal_corrections.csv")
rows = list(csv.DictReader(open("logs/regime_journal.csv", encoding="utf-8-sig", errors="ignore")))
def num(v):
    m = re.findall(r"-?\d+\.?\d*", str(v or "").replace(",", ""))
    return float(m[0]) if m else None

last_buy, hand = {}, []
for r in rows:
    k = r.get("event_kind"); tok = (r.get("token") or "")[:16].lower()
    ts = int(float(r["ts"]))
    if k == "BUY" and r.get("regime") == "B_MOMENTUM":
        last_buy[tok] = (ts, num(r.get("price")))
    elif k == "SELL" and r.get("regime") == "C_POSTPUMP" and tok in last_buy:
        bts, bpx = last_buy.pop(tok)
        u2 = usd_real(corr, r.get("ts"), tok, num(r.get("usd")) or 0.0) or 0.0
        pct = num(r.get("outcome_pct")) or 0.0
        lot = abs(u2)/abs(pct)*100 if pct else None
        hand.append(dict(ts=ts, bts=bts, tok=tok, bpx=bpx, usd=u2, pct=pct, lot=lot,
                         mfe=num(r.get("mfe_pct")), era=("post-K85" if ts >= 1791059  else "pra")))
# flip NOTE per token (regime change ...->C_POSTPUMP) SETELAH BUY B terakhir, SEBELUM SELL
flip = {}
cur = None
for r in rows:
    k = r.get("event_kind"); tok = (r.get("token") or "")[:16].lower()
    ts = int(float(r["ts"]))
    if k == "BUY":
        cur = (tok, ts, r.get("regime"))
    if k == "NOTE" and cur and tok == cur[0]:
        msg = r.get("msg") or ""
        m = re.match(r"regime change (\S+)→(\S+)", msg)
        if m and m.group(1) == "B_MOMENTUM" and m.group(2) == "C_POSTPUMP":
            px = num(r.get("price"))
            if px and cur[2] == "B_MOMENTUM":
                flip[tok] = (ts, px)  # ambil yang pertama pasca-BUY
# (flip dict diperbarui terus; ambil ts antara bts dan ts sell saat agregasi)
print(f"handover B->C: n={len(hand)} | NOTE flip ketemu: {len([h for h in hand if h['tok'] in flip])}")

rowsA = []
for h in hand:
    f = flip.get(h["tok"])
    if not f or not (h["bts"] < f[0] <= h["ts"]) or not h["lot"] or h["bpx"] is None:
        continue
    flip_pct = (f[1]/h["bpx"] - 1) * 100
    usd_flip = h["lot"] * flip_pct / 100
    rowsA.append(dict(ts=h["ts"], tok=h["tok"], usd=h["usd"], pct=h["pct"], mfe=h["mfe"],
                      flip_pct=flip_pct, usd_flip=usd_flip, era=("post-K85" if h["ts"] >= 1791059200 else "pra")))
print(f"\n=== (A) exit-on-flip vs aktual (n={len(rowsA)}) ===")
act = sum(x["usd"] for x in rowsA); cf = sum(x["usd_flip"] for x in rowsA)
print(f"aktual   : net={act:>+10,.2f}")
print(f"exit@flip: net={cf:>+10,.2f}  (delta {cf-act:>+10,.2f})")
menang = sum(1 for x in rowsA if x["usd_flip"] > x["usd"])
print(f"flip lebih baik pada {menang}/{len(rowsA)} close")
# OOS split median
cut = int(st.median([x["ts"] for x in rowsA]))
for name, sl in (("TRAIN", [x for x in rowsA if x["ts"] < cut]), ("TEST", [x for x in rowsA if x["ts"] >= cut])):
    a = sum(x["usd"] for x in sl); c2 = sum(x["usd_flip"] for x in sl)
    print(f"  {name}: aktual {a:>+9,.0f} vs flip {c2:>+9,.0f} (delta {c2-a:>+9,.0f})")
print("\n=== (B) MFE-capture trail10 utk yang MFE>=10% ===")
m10 = [x for x in rowsA if x["mfe"] is not None and 10 <= x["mfe"] < 500]
if m10:
    exp = st.median([(1 + x["mfe"]/100)*(1-0.10)-1 for x in m10]) * 100
    act_pct = st.median([x["pct"] for x in m10]) * 1
    gap = exp - act_pct
    print(f"n={len(m10)} | MFE med={st.median([x['mfe'] for x in m10]):+.1f}% | "
          f"pct_trail10_theoretis med={exp:+.1f}% vs pct aktual med={act_pct:+.1f}% (gap {gap:+.1f}pp)")
# era: masalahnya pra-K85 (bar-fill) atau masih ada di post-K85?
print("\n=== era ===")
for era in ("pra", "post-K85"):
    s = [x for x in rowsA if x["era"] == era]
    if s:
        print(f"  {era}: n={len(s)} aktual={sum(x['usd'] for x in s):>+9,.0f} flip={sum(x['usd_flip'] for x in s):>+9,.0f} | "
              f"MFE med={st.median([x['mfe'] for x in s if x['mfe'] is not None]):+.1f}%")
