# -*- coding: utf-8 -*-
"""c_onchain_selftest.py (C2) — self-test BACA-SAJA harga on-chain 4663.

Bukti pipa C2 hidup di host nyata + dibandingkan referensi DexScreener.
Tidak menulis apa pun, tidak broadcast, tidak mencetak URL RPC.
Exit: 0 semua lolos, 1 setup gagal (hop/chain), 2 ada gate dev>2% (fail-closed).
"""
import argparse
import glob
import json
import os
import sys
import urllib.request
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from regime import money, onchain_price as op                          # noqa: E402
from regime import rpc as rpcmod                                       # noqa: E402
from regime import token_meta as tm                                    # noqa: E402

STATE_GLOB = "logs/regime_state/*.json"
CACHE = "logs/regime_token_meta.json"
UA = "trenches-regime-c2-selftest/1.0"


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())


def ds_pair(token):
    """Pair DexScreener likuiditas terbesar untuk `token` -> (liq, px, quote_addr)."""
    try:
        d = get_json(f"https://api.dexscreener.com/latest/dex/tokens/{token}")
    except Exception:
        return None
    best = None
    for p in (d.get("pairs") or []):
        if str(((p.get("baseToken") or {}).get("address", ""))).lower() != token.lower():
            continue
        try:
            liq = float((p.get("liquidity") or {}).get("usd") or 0)
            px = Decimal(str(p["priceUsd"]))
            native = Decimal(str(p["priceNative"])) if p.get("priceNative") else None
        except Exception:
            continue
        if best is None or liq > best[0]:
            best = (liq, px, native, str(((p.get("quoteToken") or {}).get("address", ""))))
    if best is None:
        return None
    return {"liq": best[0], "px": best[1], "native": best[2], "quote": best[3]}


def recent_states(n):
    """State terbaru yang punya token(42) + pool_address(42/66)."""
    fs = sorted(glob.glob(STATE_GLOB), key=os.path.getmtime, reverse=True)
    out = []
    for f in fs:
        try:
            st = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        tok, pool = st.get("token"), st.get("pool_address")
        if not tok or not pool or len(str(tok)) != 42 or len(str(pool)) not in (42, 66):
            continue
        out.append(st)
        if len(out) >= n:
            break
    return out


def dec_of(view, cache, addr):
    return 18 if addr == op.ZERO else tm.fetch_token_meta(view, addr, cache=cache).decimals


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--max-dev", default="2.0")
    a = ap.parse_args()

    urls = rpcmod.load_rpc_urls()
    if not urls:
        print("GAGAL: tidak ada hop RPC (env RPC_4663 / .env) — fail-closed")
        return 1
    cli = rpcmod.RpcClient(urls)
    try:
        cli.chain_guard()
    except rpcmod.RpcError as e:
        print(f"GAGAL chain guard: {e}")
        return 1

    pin = cli.block_pin()
    view = rpcmod.PinnedView(cli, pin)
    alive = sum(1 for h in cli.health() if h["available"])
    print(f"chain 4663 OK · block {pin['number']} · {pin['hash'][:14]}… · hop hidup {alive}/{cli.hop_count}")

    dsw = ds_pair(op.WETH)
    anchor = dsw["px"] if dsw else None
    print(f"anchor ETH/USD (DexScreener): {anchor if anchor else 'TIDAK ADA -> fail-closed'}")

    cache = tm.TokenMetaCache(CACHE)
    sts = recent_states(a.n)
    print(f"posisi diperiksa: {len(sts)}\n")
    print(f"{'token':<18}{'kind':<5}{'tick':>8}{'px_onchain':>17}{'px_ref':>17}"
          f"{'devUSD%':>9}{'devETH%':>9}  verdict")
    bad = 0
    for st in sts:
        tok, pool = str(st["token"]).lower(), str(st["pool_address"]).lower()
        sym = st.get("symbol") or ""
        try:
            kind = op.resolve_kind(pool)
            toks = op.pool_tokens(view, pool, kind)
            dsp = ds_pair(tok)
            ref = dsp["px"] if dsp else None
            nat = dsp["native"] if dsp else None
            hint = (dsp["quote"] or None) if dsp else None
            q, is_c0 = op.resolve_base_quote(kind, tok, hint, onchain_tokens=toks)
            r = op.read_pool_price(view, pool=pool, base_token=tok, quote_addr=q,
                                   dec_base=tm.fetch_token_meta(view, tok, cache=cache).decimals,
                                   dec_quote=dec_of(view, cache, q), anchor_eth_usd=anchor)
        except rpcmod.ContractRevertError as e:
            print(f"{tok[:16]:<18}{'-':<5}{'-':>8}{'-':>17}{'-':>17}{'-':>9}{'-':>9}  "
                  f"TAK-TERBACA (revert EVM, hop SEHAT) {str(e)[:52]}")
            bad += 1
            continue
        except Exception as e:
            print(f"{tok[:16]:<18}{'-':<5}{'-':>8}{'-':>17}{'-':>17}{'-':>9}{'-':>9}  "
                  f"GAGAL {type(e).__name__}: {str(e)[:52]}")
            bad += 1
            continue

        px = r["px_usd"]
        dev = money.dev_pct(px, ref) if (px is not None and ref) else None
        agree = (r["base_is_c0"] == is_c0)
        # HARD = dev dalam satuan quote (ETH-terms bila quote ETH; USD-terms bila USDG)
        if r["quote_kind"] == "eth" and nat is not None and px is not None:
            hard, lab = money.dev_pct(r["px_base_in_quote"], nat), "ETH-terms"
        else:
            hard, lab = dev, "USD-terms"
        v = op.price_verdict(px_usd=px, dev_hard_pct=hard, dev_usd_pct=dev,
                             tick_ok=r["tick_ok"], agree=agree, label_hard=lab,
                             max_dev_hard=a.max_dev)
        if not v["ok"]:
            bad += 1
        g = (lambda x: "None" if x is None else f"{float(x):.10g}")
        gp = (lambda x: "None" if x is None else f"{float(x):+.3f}")
        st_txt = "OK" if v["ok"] else "FAIL-CLOSED " + "; ".join(v["reasons"])
        if v["ok"] and v["warn"]:
            st_txt = "WARN " + v["warn"]
        print(f"{tok[:16]:<18}{r['kind']:<5}{r['tick']:>8}{g(px):>17}{g(ref):>17}"
              f"{gp(dev):>9}{gp(hard):>9}  {st_txt} | q={r['quote_kind']} c0={r['base_is_c0']} "
              f"tick_dev={float(r['tick_dev_pct']):+.4f}% {sym[:8]}")
    print(f"\nhealth hop: {json.dumps(cli.health(), ensure_ascii=False)}")
    print(f"hasil: {len(sts) - bad}/{len(sts)} lolos (HARD dev<={a.max_dev}% + tick + base/quote sepakat)")
    return 0 if bad == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
