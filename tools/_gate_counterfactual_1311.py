# Counterfactual read-only: token yang DI-BLOK gate hari ini, harga sekarang vs entry_px saat blok.
# Lane: bvr_blocked, mkt_blocked, cdist_blocked (downtrend = scoring, bukan gate).
import json, os, time, urllib.request, ssl, statistics, datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
LOGS = os.path.join(ROOT, "logs")
TODAY = "13/11"
_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE

def now_price(token_full):
    if not token_full or len(token_full) != 42:
        return None
    try:
        url = f"https://api.dexscreener.com/latest/dex/tokens/{token_full}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        d = json.loads(urllib.request.urlopen(req, timeout=10, context=_CTX).read())
        for pr in d.get("pairs") or []:
            if pr.get("chainId") == "robinhood":
                p = pr.get("priceUsd")
                return float(p) if p else None
    except Exception:
        return None
    return None

# map token16 -> full addr dari state dir (fallback utk lane yang cuma simpan 16 char)
full_map = {}
for fn in os.listdir(os.path.join(LOGS, "regime_state")):
    if fn.endswith(".json"):
        full_map[fn[:-5][:16]] = fn[:-5]

lanes = ["regime_shadow_bvr_blocked", "regime_shadow_mkt_blocked", "regime_shadow_cdist_blocked"]
results = {}
for ln in lanes:
    blocks = {}  # token16 -> (iso, entry_px, symbol)
    for line in open(os.path.join(LOGS, ln + ".jsonl"), encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        if not str(r.get("iso", "")).startswith(TODAY):
            continue
        t16 = r.get("token16", "")
        ep = r.get("entry_px")
        if t16 and ep:
            blocks[t16] = (r.get("iso"), float(ep), r.get("symbol", ""), len(t16))
    rows = []
    for t16, (iso, ep, sym, tlen) in blocks.items():
        full = t16 if tlen == 42 else full_map.get(t16)
        px = now_price(full) if full else None
        time.sleep(0.15)
        if px and ep > 0:
            rows.append({"t16": t16, "sym": sym, "iso": iso, "entry_px": ep, "now_px": px,
                         "delta_pct": (px / ep - 1) * 100})
    results[ln] = rows

print(f"Counterfactual gate vs realita — token diblok {TODAY}, harga live sekarang (dexscreener):")
for ln, rows in results.items():
    if not rows:
        print(f"\n{ln}: 0 blok terukur hari ini / fetch gagal")
        continue
    deltas = [r["delta_pct"] for r in rows]
    up = sum(1 for d in deltas if d > 5)
    down = sum(1 for d in deltas if d < -5)
    print(f"\n{ln}: {len(rows)} token unik diblok")
    print(f"  median delta entry->now: {statistics.median(deltas):+.1f}%  | mean {statistics.mean(deltas):+.1f}%")
    print(f"  naik >+5%: {up} | turun <-5%: {down} | di antara: {len(deltas)-up-down}")
    for r in sorted(rows, key=lambda x: -x["delta_pct"])[:5]:
        print(f"    {r['sym']:<10} {r['iso']} entry {r['entry_px']:.3e} now {r['now_px']:.3e} {r['delta_pct']:+.1f}%")
    print("  ...5 terbawah:")
    for r in sorted(rows, key=lambda x: x["delta_pct"])[:5]:
        print(f"    {r['sym']:<10} {r['iso']} entry {r['entry_px']:.3e} now {r['now_px']:.3e} {r['delta_pct']:+.1f}%")
