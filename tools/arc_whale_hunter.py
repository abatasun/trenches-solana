# -*- coding: utf-8 -*-
"""K77-v2 — ARC Whale Hunter: parse Swap V3 events per pool (RPC mainnet.arc.io).
Swap topic0 = 0xc42079f9... | wallet = recipient (buyer) atau sender (seller).
Observasi murni — ranking net flow per wallet + alert TG."""
import sys, os, json, time, urllib.request, ssl
from collections import defaultdict
import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("TRENCHES_ROOT") or os.path.dirname(_HERE)  # dulu hardcode ke repo basi
STATE = os.path.join(ROOT, "data", "arc_whale_state.json")
RPC = "https://rpc.mainnet.arc.io"
API = "https://arc-api-production-ef9c.up.railway.app/api/tokens"
# cari .env pertama yang benar-benar punya TELEGRAM_BOT_TOKEN (repo ini, lalu legacy)
TG_ENV_CANDIDATES = [os.path.join(ROOT, ".env"),
                     r"D:/bots/eth-usdc-base-bot/.env"]


def _pick_tg_env():
    for p in TG_ENV_CANDIDATES:
        try:
            if os.path.exists(p) and "TELEGRAM_BOT_TOKEN=" in open(p, encoding="utf-8", errors="ignore").read():
                return p
        except OSError:
            pass
    return TG_ENV_CANDIDATES[0]


TG_ENV = _pick_tg_env()
SWAP_TOPIC = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
# NOTE: swap topic penuh diambil dari logs pool kemarin — pakai prefix match
ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE

def rpc(method, params):
    req = urllib.request.Request(RPC, data=json.dumps({"jsonrpc":"2.0","method":method,
        "params":params,"id":1}).encode(),
        headers={"User-Agent":"Mozilla/5.0","Content-Type":"application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=25, context=ctx).read())

def tg_send(msg):
    token, chat = "", ""
    if os.path.exists(TG_ENV):
        for line in open(TG_ENV, encoding="utf-8", errors="ignore"):
            if line.startswith("TELEGRAM_BOT_TOKEN="):
                token = line.split("=",1)[1].strip()
            elif line.startswith("TELEGRAM_CHAT_ID="):
                chat = line.split("=",1)[1].strip()
    if not token or not chat:
        print("[TG] not configured"); return
    try:
        import urllib.parse as up
        data = up.urlencode({"chat_id": chat, "text": msg}).encode()
        urllib.request.urlopen(urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage", data=data), timeout=10)
        print("[TG] sent")
    except Exception as e:
        print(f"[TG] fail {str(e)[:50]}")

def eth(w):
    try: return float(w or 0)/1e18
    except: return 0.0

def signed_int(hexstr):
    """int256 → signed (amount0/amount1 bisa negatif)."""
    v = int(hexstr, 16)
    if v >= 2**255: v -= 2**256
    return v

def argus_manual():
    """$ARGUS asli (launchpad token, TIDAK ada di arcscreener bonding API).
    Kontrak terverifikasi via RPC eth_call (symbol=ARGUS, name=Argus).
    Pool ditemukan via getLogs swap di block terakhir per kontrak."""
    return [{
        "symbol": "ARGUS", "name": "Argus (launchpad native)",
        "token": "0xece5ca8bf9220718e5727754026757512212cb3c",
        # FIX: pool asli dari K78 tracker (arc_lp_profit.py). Resolusi via Transfer
        # logs menghasilkan alamat salah → 0 swap. Pool ini terbukti 169 swap/2000 blk.
        "pool": "0x6a3bacaa6493734c1ac221ebf42cf530a96c1e02",
        "liquidityEth": 99999999,
    }]

def api_tokens():
    """Daftar token ARC dari arcscreener API — retry; [] kalau API mati
    (dulu: satu IncompleteRead = tool crash total)."""
    last = None
    for i in range(3):
        try:
            req = urllib.request.Request(API, headers={"User-Agent":"Mozilla/5.0","Accept":"application/json"})
            data = json.loads(urllib.request.urlopen(req, timeout=25, context=ctx).read())
            return data if isinstance(data, list) else (data.get("tokens") or [])
        except Exception as e:
            last = e
            time.sleep(2 * (i + 1))
    print(f"  [API] token list gagal ({str(last)[:60]}) — lanjut pakai pool manual saja")
    return []


def extra_watchlist_pools():
    """Pool tambahan manual (mis. ARGUS launchpad token) — diambil dari
    arcscreener by symbol."""
    pools = []
    try:
        req = urllib.request.Request(API, headers={"User-Agent":"Mozilla/5.0","Accept":"application/json"})
        tokens = json.loads(urllib.request.urlopen(req, timeout=25, context=ctx).read())
        tokens = tokens if isinstance(tokens, list) else tokens.get("tokens") or []
        for t in tokens:
            sym = (t.get("symbol") or "").upper()
            if sym in ("ARGUS", "富贵", "JACOB", "DEMOTHREE"):  # token menarik dgn bukti
                if float(t.get("liquidityEth") or 0) > 0 or t.get("pool"):
                    pools.append(t)
    except Exception as e:
        print(f"  watchlist extras err: {str(e)[:50]}")
    return pools


def main():
    st = {}
    if os.path.exists(STATE):
        st = json.load(open(STATE, encoding="utf-8"))
    now = time.time()
    print(f"[ARC-WHALE v2] run {datetime.datetime.now().strftime('%d/%m %H:%M')}")
    tokens = api_tokens()
    tokens.sort(key=lambda t: -float(t.get("liquidityEth") or 0))
    extras = extra_watchlist_pools() + argus_manual()
    seen_pools = set()
    merged = []
    for t in extras + tokens:  # extras dulu: pool manual (ARGUS) harus lolos slice top-14
        p = (t.get("pool") or "").lower()
        if p and p not in seen_pools:
            seen_pools.add(p)
            merged.append(t)
    top = merged[:14]
    latest = int(rpc("eth_blockNumber", [])["result"], 16)
    from_blk = latest - 2000
    print(f"  block {from_blk:,}→{latest:,} | top {len(top)} pool (Swap V3)")
    whale = defaultdict(lambda: {"buy": 0.0, "sell": 0.0, "tokens": set(), "native_buy": 0.0})
    swaps = 0
    for t in top:
        pool = (t.get("pool") or "").lower()
        sym = (t.get("symbol") or "?")[:12]
        liq = float(t.get("liquidityEth") or 0)
        tok_addr = (t.get("token") or "").lower()
        if not pool and tok_addr:
            # resolve pool via Transfer logs token (lihat counterparty pool kontrak)
            try:
                rt = rpc("eth_getLogs", [{"fromBlock": hex(from_blk), "toBlock": hex(latest),
                                          "address": tok_addr}])
                logs_t = rt.get("result") or []
                cand = {}
                for lg in logs_t:
                    a = lg.get("address","").lower()
                    if a != tok_addr:
                        cand[a] = cand.get(a,0)+1
                pool = max(cand, key=cand.get) if cand else ""
            except Exception:
                pool = ""
        if not pool or (liq < 10000 and liq < 99999998):
            continue
        try:
            r = rpc("eth_getLogs", [{"fromBlock": hex(from_blk), "toBlock": hex(latest),
                                     "address": pool, "topics": [SWAP_TOPIC]}])
        except Exception:
            continue
        logs = r.get("result") or []
        swaps += len(logs)
        # decode Swap V3: data = [amount0(int256), amount1(int256), sqrtPrice, liquidity, tick]
        # pairToken = 0x0bd7d3... (WETH?) atau 0x3600... (USDC?) — tentukan arah via amount sign
        # simplifikasi: amount0 negatif = wallet dapat token0 (beli dgn token0) dst.
        for lg in logs:
            data = lg.get("data","")
            if len(data) < 6+64*2: continue
            a0 = signed_int(data[2+0:2+64])
            a1 = signed_int(data[2+64:2+128])
            # recipient (penerima output) = topics[2]
            recipient = ("0x"+lg["topics"][2][-40:]).lower() if len(lg.get("topics",[]))>2 else None
            sender = ("0x"+lg["topics"][1][-40:]).lower() if len(lg.get("topics",[]))>1 else None
            # pairToken WETH/native → yang positive sisi = masuk ke recipient
            pair = (t.get("pairToken") or "").lower()
            pair_is_weth = pair in ("0x0bd7d308f8e1639fab988df18a8011f41eacad73",
                                    "0x3600000000000000000000000000000000000000")
            # amount0 = delta token0 (biasanya native/USDC), amount1 = delta token1
            # utk ranking: pakai nilai absolut terbesar sebagai "flow" — cukup utk rank
            flow = max(abs(a0), abs(a1))
            if recipient and recipient not in ("0x"+"0"*40,):
                d = whale.setdefault(recipient, {"buy": 0.0, "sell": 0.0, "tokens": set()})
                d["buy"] += flow
                d["tokens"].add(sym)
            if sender and sender not in ("0x"+"0"*40,):
                d2 = whale.setdefault(sender, {"buy": 0.0, "sell": 0.0, "tokens": set()})
                d2["sell"] += flow
                d2["tokens"].add(sym)
        time.sleep(0.4)
    print(f"  swaps terbaca: {swaps} | wallets: {len(whale)}")
    rank_buy = sorted(whale.items(), key=lambda x: -x[1]["buy"])[:10]
    rank_sell = sorted(whale.items(), key=lambda x: -x[1]["sell"])[:10]
    print("\n  TOP AKUMULASI (flow units, ~16 jam):")
    for w, d2 in rank_buy:
        print(f"    {w[:18]:<18} flow {d2['buy']:>15,.0f} | {sorted(d2['tokens'])[:2]}")
    print("\n  TOP DISTRIBUSI (flow units):")
    for w, d2 in rank_sell:
        print(f"    {w[:18]:<18} flow {d2['sell']:>15,.0f} | {sorted(d2['tokens'])[:2]}")
    st["v2_runs"] = (st.get("v2_runs") or [])[-30:]
    st["v2_runs"].append({"ts": now, "swaps": swaps, "wallets": len(whale),
                          "top_buy": [(w, d2["buy"]) for w, d2 in rank_buy[:5]]})
    save = json.dumps(st)
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    open(STATE, "w", encoding="utf-8").write(save)
    if rank_buy:
        msg = "🐋 ARC WHALE v2 (Swap V3, ~16 jam):\n"
        for w, d2 in rank_buy[:5]:
            msg += f"  BUY flow {d2['buy']:,.0f} | {sorted(d2['tokens'])[0] if d2['tokens'] else '?'} | {w[:10]}…\n"
        tg_send(msg)
    print("[ARC-WHALE v2] done")

if __name__ == "__main__":
    main()
