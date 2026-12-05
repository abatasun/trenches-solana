# Winner-vs-loser counterfactual dalam % dan $: token diblok gate (12/11 ±24j, 13/11 mark-to-now),
# entry_px saat blok -> harga live now. Sizing tier K104 (banner live): MC>=10k:$50, >=100k:$100,
# >=1M:$500, >=10M:$1000, <10k SKIP. Biaya round-trip 2,5% (preseden K105/replay).
import json, os, time, ssl, urllib.request, datetime

ROOT = r"D:\bots\trenches-playbook-bot"
LOGS = os.path.join(ROOT, "logs")
CTX = ssl.create_default_context(); CTX.check_hostname = False; CTX.verify_mode = ssl.CERT_NONE
COST_RT = 0.025  # biaya round-trip 2,5%

def fetch(full):
    try:
        url = f"https://api.dexscreener.com/latest/dex/tokens/{full}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        d = json.loads(urllib.request.urlopen(req, timeout=10, context=CTX).read())
        px = mc = None
        for pr in d.get("pairs") or []:
            if pr.get("chainId") != "robinhood":
                continue
            p = pr.get("priceUsd")
            if p and not px:
                px = float(p)
            if pr.get("marketCap") and not mc:
                mc = float(pr["marketCap"])
            if pr.get("fdv") and not mc:
                mc = mc or float(pr["fdv"])
        return px, mc
    except Exception:
        return None, None

def tier_size(mcap):
    if mcap is None: return None
    if mcap >= 10_000_000: return 1000.0
    if mcap >= 1_000_000: return 500.0
    if mcap >= 100_000: return 100.0
    if mcap >= 10_000: return 50.0
    return 0.0  # di bawah tier = SKIP entry (tidak akan masuk portofolio)

full_map = {}
for fn in os.listdir(os.path.join(LOGS, "regime_state")):
    if fn.endswith(".json"):
        full_map[fn[:-5][:16]] = fn[:-5]

LANES = {"B quality": "regime_shadow_bvr_blocked", "market-dump": "regime_shadow_mkt_blocked",
         "C dist": "regime_shadow_cdist_blocked"}
DAYS = ["12/11", "13/11"]

cache = {}  # full -> (px, mcap_now)
def px_of(t16, tl):
    full = t16 if tl == 42 else full_map.get(t16)
    if not full: return None, None, None
    if full not in cache:
        cache[full] = fetch(full)
        time.sleep(0.12)
    px, mc = cache[full]
    return full, px, mc

print(f"{'cohort':<22}{'n':>4} | {'Σwin%':>8} {'Σloss%':>8} {'netEW%':>8} | "
      f"{'$gross':>8} {'$net2.5%':>9} {'skipMC':>6}")
grand = {}
for day in DAYS:
    for label, ln in LANES.items():
        blocks = {}
        try:
            for line in open(os.path.join(LOGS, ln + ".jsonl"), encoding="utf-8"):
                try: r = json.loads(line)
                except Exception: continue
                if not str(r.get("iso", "")).startswith(day): continue
                t16 = r.get("token16", "")
                px = r.get("entry_px") or r.get("px")
                if t16 and px: blocks[t16] = (float(px), r.get("symbol", ""), len(t16), r.get("mcap_usd"))
        except FileNotFoundError:
            continue
        deltas, sizes, skipped = [], [], 0
        for t16, (ep, sym, tl, mcap_rec) in blocks.items():
            full, p, mc_now = px_of(t16, tl)
            if not p or ep <= 0: continue
            d = (p / ep - 1) * 100
            deltas.append(d)
            mc = mcap_rec if mcap_rec else mc_now
            s = tier_size(mc)
            if s is None or s == 0:
                skipped += 1
            else:
                sizes.append((s, d))
        if not deltas:
            print(f"{day+' '+label:<22}{0:>4} | -")
            continue
        wsum = sum(d for d in deltas if d > 0)
        lsum = sum(d for d in deltas if d < 0)
        net = sum(deltas) / len(deltas)
        gross = sum(s * d / 100 for s, d in sizes)
        netc = sum(s * (d / 100 - COST_RT) for s, d in sizes)
        tot = sum(s for s, _ in sizes)
        key = day + " " + label
        grand[key] = (len(deltas), wsum, lsum, net, gross, netc)
        print(f"{key:<22}{len(deltas):>4} | {wsum:>+8.1f} {lsum:>+8.1f} {net:>+8.1f} | "
              f"{gross:>+8.2f} {netc:>+9.2f} {skipped:>6}")

print()
tot_n = sum(v[0] for v in grand.values())
tw = sum(v[1] for v in grand.values()); tl_ = sum(v[2] for v in grand.values())
tnet = sum(v[3] * v[0] for v in grand.values()) / tot_n if tot_n else 0
tgross = sum(v[4] for v in grand.values()); tnetc = sum(v[5] for v in grand.values())
print(f"TOTAL: {tot_n} entri hipotetis | Σwin {tw:+.1f}% vs Σloss {tl_:+.1f}% | net equal-weight {tnet:+.1f}%")
print(f"        $ tier-K104: gross {tgross:+.2f} | setelah biaya 2,5% {tnetc:+.2f}")
print("(13/11 = mark-to-now horizon jam; 12/11 = ±24j. Aproksimasi m-to-m, bukan replay exit-rule.)")
