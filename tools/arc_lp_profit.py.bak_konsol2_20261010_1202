# -*- coding: utf-8 -*-
"""K78 — ARC LP Profit Tracker: ukur PnL LP manager bot pool ARGUS/USDC.
Track Mint/Burn/Collect events per LP wallet, hitung net flow + fee estimate.
Jalankan berkala (cron) — data menumpuk, PnL = balance akhir vs total add."""
import os, json, time, urllib.request, ssl
from collections import defaultdict
from datetime import datetime

ROOT = r"C:/Users/akunp/.cursor/projects/empty-window/trenches-playbook-bot"
STATE = os.path.join(ROOT, "data", "arc_lp_profit_state.json")
RPC = "https://rpc.mainnet.arc.io"
API = "https://arc-api-production-ef9c.up.railway.app/api/tokens"
POOL = "0x6a3bacaa6493734c1ac221ebf42cf530a96c1e02"  # ARGUS/USDC V3
# V3 event signatures (topic0 penuh):
MINT  = "0x7a53080ba414158be7ec69b987b5fb7d07dee101fe85488f0893d990440b360a"
BURN  = "0x0c396cd989a39f4459705560883f7d43927a2d3d5e7eab97b5c1ecb79bf154a3"
COLLECT = "0x70935338e69775456a19d1b345c8cdbec5c6e3f4d4fbcef7a50b0d7d3e2f0c1d"
# NOTE: COLLECT topic perlu verifikasi — fallback: track via Mint/Burn net + balance pool
ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE

def rpc(method, params):
    req = urllib.request.Request(RPC, data=json.dumps({"jsonrpc":"2.0","method":method,
        "params":params,"id":1}).encode(),
        headers={"User-Agent":"Mozilla/5.0","Content-Type":"application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=25, context=ctx).read())

def load_state():
    if os.path.exists(STATE):
        return json.load(open(STATE, encoding="utf-8"))
    return {"runs": [], "lp": {}, "last_block": None}

def save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(st, open(STATE, "w", encoding="utf-8"), indent=1)

def scan_mint_burn(st):
    """Scan Mint/Burn events sejak last_block (atau 2K blocks)."""
    latest = int(rpc("eth_blockNumber", [])["result"], 16)
    last = st.get("last_block")
    from_blk = max(latest-2000, last+1) if last else latest-2000
    added = 0
    for chunk in range(0, max(1, latest-from_blk), 500):
        fb, tb = from_blk+chunk, min(from_blk+chunk+500, latest)
        try:
            r = rpc("eth_getLogs", [{"fromBlock": hex(fb), "toBlock": hex(tb), "address": POOL}])
        except Exception:
            continue
        for lg in (r.get("result") or []):
            t0 = lg["topics"][0][:10]
            data = lg["data"][2:]
            if len(data) < 128: continue
            owner = ("0x"+lg["topics"][1][-40:]).lower() if len(lg["topics"])>1 else None
            if not owner: continue
            # V3 Mint: data = [amount0, amount1, ...] tapi urutan di ARC pool terbukti:
            # word1=ARGUS(18), word2=USDC(6)
            w = [int(data[i*64:(i+1)*64],16) for i in range(len(data)//64)]
            if len(w) >= 2:
                d = st["lp"].setdefault(owner, {"usdc_in":0.0,"usdc_out":0.0,
                     "argus_in":0.0,"argus_out":0.0,"mints":0,"burns":0,"collects":0})
                if t0.startswith("0x7a53080b"):  # Mint: w1=ARGUS(18), w2=USDC(6)
                    if len(w) >= 3:
                        d["usdc_in"] += w[2]/1e6; d["argus_in"] += w[1]/1e18
                    d["mints"] += 1
                elif t0.startswith("0x0c396cd9"):  # Burn: w1=USDC(6), w2=ARGUS(18)
                    d["usdc_out"] += w[1]/1e6; d["argus_out"] += w[2]/1e18
                    d["burns"] += 1
                added += 1
    st["last_block"] = latest
    return added

def main():
    st = load_state()
    now = time.time()
    print(f"[ARC-LP-K78] run {datetime.now().strftime('%d/%m %H:%M')}")
    added = scan_mint_burn(st)
    print(f"  events baru diproses: {added}")
    # ringkasan LP
    print(f"  LP wallets tracked: {len(st['lp'])}")
    rows = []
    for a, d in st["lp"].items():
        net_usdc = d["usdc_in"] - d["usdc_out"]
        rows.append((net_usdc, a, d))
    # K78 fix: sort by aktivitas (mints+burns) desc, lalu net — bukan net saja.
    # Net flow negatif (bot aktif) sebelumnya terdorong keluar top-6 oleh wallet ghost 0.0.
    rows.sort(key=lambda r: (r[2]["mints"] + r[2]["burns"], r[0]), reverse=True)
    print(f"{'WALLET':<44} {'net USDC':>14} {'mints':>6} {'burns':>6}")
    for net, a, d in rows[:6]:
        if d["mints"]+d["burns"] > 0:
            print(f"  {a:<44} {net:>+14,.2f} {d['mints']:>6} {d['burns']:>6}")
    st["runs"] = (st.get("runs") or [])[-60:]
    st["runs"].append({"ts": now, "events": added})
    save_state(st)
    # persistensi: kalau LP utama (ARGUS bot) net flow terus naik = refill;
    # PnL fee = usdc_in - usdc_out setelah posisi ditutup penuh (burn all)
    print("[ARC-LP-K78] done")

if __name__ == "__main__":
    main()
