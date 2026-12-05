import os, sys, json, urllib.request
os.environ["TRENCHES_NETWORK"] = "solana"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))
from regime.config import RegimeConfig
from regime import engine as E
cfg = RegimeConfig()

def gj(url):
    r = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    return json.loads(urllib.request.urlopen(r, timeout=25).read())

for page in (1, 2, 3):
    d = gj(f"{cfg.geckoterminal_base}/networks/{cfg.network}/trending_pools?page={page}")
    rows = d.get("data", [])
    print(f"--- page {page}: {len(rows)} pool")
    for p in rows[:10]:
        a = p.get("attributes", {})
        rel = (p.get("relationships", {}).get("base_token", {}).get("data", {}) or {}).get("id", "")
        tok = rel.split("_", 1)[1] if "_" in rel else ""
        print(f"   {(a.get('name') or '?')[:26]:26} created={str(a.get('pool_created_at'))[:19]:20} vol24h={float(a.get('volume_usd',{}).get('h24') or 0):>12,.0f} tok={tok[:12]}")

# majors via paket top-level
try:
    from major_dip.universe import discover_major_pools
    maj = discover_major_pools(cfg)
    print("majors n =", len(maj), [m.get("symbol") for m in maj[:8]])
except Exception as ex:
    print("majors ERR", type(ex).__name__, ex)
