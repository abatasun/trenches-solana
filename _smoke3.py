import os, sys
os.environ["TRENCHES_NETWORK"] = "solana"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))
from regime.config import RegimeConfig
cfg = RegimeConfig()
from major_dip.universe import discover_major_pools
maj = discover_major_pools(cfg)
print("majors n =", len(maj))
for m in maj[:10]:
    print(f"   {m['symbol'][:14]:14} mcap ${m['mcap']:>14,.0f} liq ${m['liq']:>12,.0f} tok={m['token'][:10]}")
