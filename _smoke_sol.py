import os, sys
os.environ["TRENCHES_NETWORK"] = "solana"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))
from regime.config import RegimeConfig
from regime import engine as E
from regime.state import STATE_DIR
cfg = RegimeConfig()
print("cfg.network   =", cfg.network, "| _NET =", E._NET, "| _SOL_NET =", E._SOL_NET, "| gmgn =", E._GMGN_CHAIN)
print("ROOT          =", E.ROOT, "| STATE_DIR =", STATE_DIR)
print("valid EVM     =", E.is_token_ident("0x" + "a"*40))
print("valid b58     =", E.is_token_ident("So11111111111111111111111111111111111111112"))
pools = E.discover_new_pools(cfg, max_new=8)
print("discovery n   =", len(pools))
for p in pools[:6]:
    print("   umur", p["age_h"], "h |", p["pool"][:45], "|", p["symbol"][:12])
print("price SOL k85 =", E._k85_fetch_price("So11111111111111111111111111111111111111112"))
try:
    from regime.major_dip.universe import discover_major_pools
    maj = discover_major_pools(cfg)
    print("majors n      =", len(maj))
    for m in maj[:4]:
        print("   ", m.get("symbol"), "|", str(m.get("pair"))[:44])
except Exception as ex:
    print("majors ERR", type(ex).__name__, ex)
