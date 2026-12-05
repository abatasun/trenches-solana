"""Major Dip universe discovery — pool MAJOR via dexscreener.

Gate: mcap > $50M & liq > $500K (di pool terbesar token).
[K188b 27/11] Network-aware: seed & fetch ikut cfg.network (instance Solana di
D:/bots/trenches-solana). Seed Solana = blue-chip mcap besar; tetap divalidasi
dexscreener (chainId == cfg.network) jadi mint salah/basi otomatis gugur.
"""
from __future__ import annotations

import json
import urllib.request

DEX_TOKENS = "https://api.dexscreener.com/latest/dex/tokens/{addr}"

# Seed EVM Robinhood (besar, dikenal) — perilaku RH tidak berubah.
_EVM_SEEDS = [
    ("0x39dbed3a2bd333467115de45665cc57f813c4571", "PONS"),
    ("0x020bfc650a365f8bb26819deaabf3e21291018b4", "CASHCAT"),
    ("0xca9c78dd337a67f6e0077f65f5e9218719d30edf", "NET"),
]

# Seed Solana blue-chip (mcap >> $50M saat ditulis 27/11) — divalidasi runtime.
_SOL_SEEDS = [
    ("So11111111111111111111111111111111111111112", "SOL"),
    ("EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "USDC"),
    ("JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN", "JUP"),
    ("DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263", "BONK"),
    ("EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm", "WIF"),
    ("jtojtomepa8beP8AuQc6eXt5FriJwfFMwQx2v2f9mCL", "JTO"),
    ("4k3Dyjzvzp8eMZWUXbBCjEvwSkkk59S5iCNLY3QrkX6R", "RAY"),
    ("HZ1JovNiVvGrGNiiYvEozEVgZ58xaU3RKwX8eACQBCt3", "PYTH"),
]


def _get_json(url: str, timeout: int = 15):
    req = urllib.request.Request(url, headers={"Accept": "application/json",
                                               "User-Agent": "Mozilla/5.0"})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def _gecko_fetch(url: str, timeout: int = 15):
    """Fetch Gecko lewat gerbang pacing engine bila tersedia (hindari 429 senyap).

    Import lazy: regime.engine meng-import modul ini DI DALAM run_forever, jadi
    saat fungsi ini dipanggil dari engine, engine sudah termuat penuh (tak ada
    siklus import). Dipanggil standalone → fallback _get_json.
    """
    try:
        from regime import engine as _eng
    except Exception:                     # engine belum/tak bisa dimuat → fetch polos
        return _get_json(url, timeout=timeout)
    return _eng._gecko_json(url, timeout=timeout)


def discover_major_pools(cfg) -> list[dict]:
    """Return list kandidat MAJOR: {token, symbol, pair, mcap, liq, vol24}.

    Sumber: seed statis (per network) + discovery dinamis dari GeckoTerminal
    trending network instance; validasi akhir selalu dexscreener.
    """
    seeds = list(_SOL_SEEDS if getattr(cfg, "network", "robinhood") == "solana"
                 else _EVM_SEEDS)
    _seed_addrs = {a.lower() for a, _ in seeds}
    # Discovery dinamis: trending pools network instance via Gecko
    try:
        pools = _gecko_fetch(
            f"{cfg.geckoterminal_base}/networks/{cfg.network}/pools"
            f"?sort=h24_volume_usd_liquidity_desc&limit=20").get("data", [])
        for pl in pools:
            rel = (pl.get("relationships", {}).get("base_token", {})
                   .get("data", {}).get("id") or "")
            if "_" in rel:
                addr = rel.split("_", 1)[1]
                a = pl.get("attributes", {})
                liq = float(a.get("reserve_in_usd") or 0)
                if liq >= cfg.min_liquidity_usd:
                    seeds.append((addr, a.get("name", "?").split(" / ")[0]))
    except Exception:
        pass  # discovery gagal = pakai seeds statis saja
    seen: set[str] = set()
    out = []
    for addr, label in seeds:
        if addr in seen:
            continue
        seen.add(addr)
        try:
            j = _get_json(DEX_TOKENS.format(addr=addr))
        except Exception:
            continue
        pairs = [p for p in (j.get("pairs") or []) if p.get("chainId") == cfg.network]
        if not pairs:
            continue
        # [K188b] pakai pair yang BASE-nya token ini; kalau tidak, pair terliquids
        # bisa base token LAIN (mis. USDC → pair PUMP/USDC) → symbol & mcap salah.
        own = [p for p in pairs
               if ((p.get("baseToken") or {}).get("address") or "").lower() == addr.lower()]
        cand = own or pairs
        cand.sort(key=lambda p: -float((p.get("liquidity") or {}).get("usd") or 0))
        p = cand[0]
        mcap = float(p.get("marketCap") or p.get("fdv") or 0)
        liq = float((p.get("liquidity") or {}).get("usd") or 0)
        if liq < cfg.min_liquidity_usd:
            continue
        # Gate mcap: dexscreener tak selalu punya marketCap/fdv (mis. WSOL native).
        # Seed blue-chip boleh lolos saat mcap TIDAK DIKETAHUI; kalau mcap ada dan
        # di bawah gate tetap gugur (termasuk seed).
        if mcap < cfg.min_mcap_usd and not (mcap == 0 and addr.lower() in _seed_addrs):
            continue
        out.append({
            "token": addr,
            "symbol": (p.get("baseToken") or {}).get("symbol") or label,
            "pair": p.get("pairAddress"),
            "mcap": mcap, "liq": liq,
            "vol24": float((p.get("volume") or {}).get("h24") or 0),
        })
    return out
