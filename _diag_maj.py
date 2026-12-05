import json, urllib.request
for addr, lbl in [("So11111111111111111111111111111111111111112","SOL"),
                  ("EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v","USDC")]:
    r = urllib.request.Request(f"https://api.dexscreener.com/latest/dex/tokens/{addr}",
                               headers={"User-Agent": "Mozilla/5.0"})
    j = json.loads(urllib.request.urlopen(r, timeout=20).read())
    ps = [p for p in (j.get("pairs") or []) if p.get("chainId") == "solana"]
    ps.sort(key=lambda p: -float((p.get("liquidity") or {}).get("usd") or 0))
    print(f"--- {lbl}: {len(j.get('pairs') or [])} pair total, {len(ps)} solana")
    for p in ps[:3]:
        print("   base=", (p.get("baseToken") or {}).get("symbol"), "| mcap=", p.get("marketCap"),
              "| fdv=", p.get("fdv"), "| liq=", (p.get("liquidity") or {}).get("usd"))
