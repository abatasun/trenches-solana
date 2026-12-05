# -*- coding: utf-8 -*-
"""pool_depth.py — C4: KEDALAMAN POOL TERVALIDASI (log-swap) + impact entry/exit.

Prinsip (konsep user): jangan bergantung pada satu sumber harga/kedalaman, dan
jangan ubah gate tanpa OOS. Modul ini:

  1. Mengubah log `Swap` mentah -> M2 (kedalaman dari impact TERUKUR) + OBS
     (impact terukur langsung pada skala $1.000).
  2. Membandingkannya dengan M1 (`liquidity.usd` API) -> rasio/dev.
  3. Menghitung impact entry & exit yang SADAR-DESIMAL (`Decimal`) untuk
     dipakai C4 di lane (shadow dulu; gate tidak diubah).

Bukti live (10/10, 10 pool): `getLiquidity()` v4 & `liquidity()` v3 di fork RH
TIDAK bisa dipakai (4 pool v4 -> 2,9277e22 nyaris identik; v3 -> nilai tak
konsisten dgn slot0). Karena itu M2 = satu-satunya sumber-rantai yang sah.

Rasio M2/(M1/4) terukur 0,504 / 0,504 / 0,513 pada 3 pool ber-log cukup ->
beda M1 vs M2 = KONSTANTA definisi (~8x), bukan derau. Ini dipakai sebagai
kalibrasi, bukan sebagai alasan menaikkan/menurunkan gate.
"""
from __future__ import annotations

import time

from regime import impact, money

__all__ = ["SPAN_DEFAULT", "SIDE_QUOTE", "SIDE_BASE", "fetch_swap_logs",
           "swap_notionals", "swap_directions",
           "depth_from_logs", "depth_report", "impact_estimate"]

SPAN_DEFAULT = 50000
BAND_DEFAULT = ("300", "3000")
TARGET_DEFAULT = "1000"
FEE_DEFAULT = "0.3"
MAX_DEV_DEFAULT = "50"


def fetch_swap_logs(client, pool, kind, span_blocks=SPAN_DEFAULT, pin=None):
    """Log `Swap` pool (v3: alamat pool; v4: PoolManager + poolId sbg topic1).

    `client` = objek apa pun ber-`call(method, params)` (RpcClient / fake di tes).
    Mengembalikan (logs, span_terpakai); span turun bertahap bila hop membatasi.
    """
    if kind not in ("v3", "v4"):
        raise ValueError(f"kind tidak dikenal: {kind!r}")
    topic = impact.SWAP_V3_TOPIC if kind == "v3" else impact.SWAP_V4_TOPIC
    to_block = pin.block_tag if pin is not None else "latest"
    to_num = pin.block_number if pin is not None else None
    frm_pool = pool if kind == "v3" else "0x8366a39cc670b4001a1121b8f6a443a643e40951"
    topics = [topic] if kind == "v3" else [topic, pool]
    last_err = None
    for span in (span_blocks, span_blocks // 5, span_blocks // 25):
        if span <= 0:
            continue
        params = {"fromBlock": hex(to_num - span) if to_num is not None else f"latest-{span}",
                  "toBlock": to_block, "address": frm_pool, "topics": topics}
        try:
            logs = client.call("eth_getLogs", [params])
        except Exception as e:                                   # noqa: BLE001
            last_err = e
            continue
        if logs:
            return logs, span
        time.sleep(0.2)
    if last_err is not None:
        raise last_err
    return [], None


SIDE_QUOTE = "quote"
SIDE_BASE = "base"


def _side_amount(s, base_is_c0, side):
    """Ambil sisi yang diminta dari satu swap (base_is_c0: base = token0)."""
    if side == SIDE_BASE:
        return s["amount0"] if base_is_c0 else s["amount1"]
    return s["amount1"] if base_is_c0 else s["amount0"]


def swap_notionals(swaps, base_is_c0, dec_quote, quote_usd, side=SIDE_QUOTE):
    """USD per swap dari sisi `quote` (default) atau sisi `base`."""
    out = []
    for s in swaps:
        a = _side_amount(s, base_is_c0, side)
        out.append(money.amount_usd(abs(a), dec_quote, quote_usd))
    return out


def swap_directions(swaps, base_is_c0, side=SIDE_QUOTE):
    """+1/-1/0: arah aliran sisi yang dipilih (0 = nol, dianggap batas)."""
    out = []
    for s in swaps:
        a = _side_amount(s, base_is_c0, side)
        out.append(0 if a == 0 else (1 if a > 0 else -1))
    return out


def depth_side_plan(quote_kind, dec_base, px_onchain=None, px_api=None,
                    anchor_eth_usd=None):
    """Rencana sisi + skala USD utk depth dari kode quote (MURNI, tanpa I/O).

    quote usdg/eth -> sisi QUOTE (1x / anchor ETH). Quote lain (mis. pool v4
    dgn quote non-USDG/ETH) -> sisi BASE, skala dari px base: `px_onchain`
    dulu (independen), kalau kosong `px_api` (DITANDAI "pendekatan").

    Kembalikan dict {side, dec, unit_usd, src, err}. `err != None` = tak bisa
    dihitung (fail-closed) dan `unit_usd` tak boleh dipakai.
    """
    qk = (quote_kind or "").lower()
    out = {"side": SIDE_QUOTE, "dec": None, "unit_usd": None, "src": None, "err": None}
    if qk == "usdg":
        out.update(dec=6, unit_usd=money.D(1), src="quote-usdg")
        return out
    if qk == "eth":
        a = impact._pos(anchor_eth_usd)
        out.update(dec=18, unit_usd=a, src="quote-eth")
        if a is None:
            out["err"] = "anchor ETH kosong"
        return out
    out["side"], out["src"] = SIDE_BASE, "px_onchain"
    pxb = impact._pos(px_onchain)
    if pxb is None:
        pxb, out["src"] = impact._pos(px_api), "px_api(pendekatan)"
    if pxb is None:
        out["err"] = f"quote {qk or '?'}: tanpa harga base (px kosong)"
        return out
    if dec_base is None:
        out["unit_usd"] = pxb
        out["err"] = f"quote {qk or '?'}: tanpa desimal base"
        return out
    out.update(dec=int(dec_base), unit_usd=pxb)
    return out


def depth_from_logs(logs, kind, base_is_c0, dec_quote, quote_usd,
                    target_usd=TARGET_DEFAULT, band=BAND_DEFAULT, min_notional="10",
                    side=SIDE_QUOTE):
    """Log mentah -> M2 (kedalaman) + OBS (impact terukur pada skala target).

    `side="base"` dipakai bila quote tidak punya faktor USD (mis. pool v4
    dgn quote non-USDG/ETH): impact% tetap dari rasio sqrtPrice (bebas
    desimal), sedangkan skala USD memakai harga token BASE -> sumber skala
    WAJIB dilaporkan pemanggil (bukan independen).
    """
    swaps = impact.sort_swaps([impact.decode_swap(x, kind) for x in logs])
    notionals = swap_notionals(swaps, base_is_c0, dec_quote, quote_usd, side=side)
    dirs = swap_directions(swaps, base_is_c0, side=side)
    pts = impact.points_from_swaps(swaps, notionals, directions=dirs)
    m2 = impact.implied_depths(pts, min_notional_usd=min_notional, target_usd=target_usd)
    obs = impact.observed_impact_pct(pts, min_usd=band[0], max_usd=band[1],
                                     target_usd=target_usd)
    return {"n_logs": len(logs), "n_points": len(pts), "m2": m2, "obs": obs}


def depth_report(depth_api_usd, depth_from_logs_out, target_usd=TARGET_DEFAULT,
                 fee_pct=FEE_DEFAULT, max_dev_pct=MAX_DEV_DEFAULT, label_api="API"):
    """Gabungan M1 vs M2 + OBS. `ok` = depth tervalidasi (dua metode sepakat).

    Catatan definisi: `liquidity.usd` API = nilai TOTAL pool (dua sisi), sedangkan
    depth M2 = kedalaman efektif model `impact = n/(2*depth)`. Karena itu M1
    dikonversi dulu: `depth_api_model = liquidity_usd / 4` (bukti: rasio M2/(M1/4)
    terukur 0,50-0,51 di 3 pool). Rasio tetap dilaporkan mentah supaya kalibrasi
    bisa ditinjau ulang.
    """
    m2, obs = depth_from_logs_out["m2"], depth_from_logs_out["obs"]
    depth_emp = m2["depth_at_target"] or m2["depth_med"]
    api = impact._pos(depth_api_usd)
    depth_api_model = None if api is None else api / money.D(4)
    ratio = None
    if depth_api_model and depth_emp:
        ratio = depth_emp / depth_api_model
    verdict = impact.depth_verdict(depth_api_model, depth_emp, max_dev_pct=max_dev_pct,
                                   label_api=label_api, label_emp="log-swap")
    gate_pct = None if api is None else (money.D(fee_pct)
                                        + money.D(target_usd) / api * money.D(100))
    return {"target_usd": money.D(target_usd), "depth_api_usd": api,
            "depth_api_model": depth_api_model, "depth_emp_usd": depth_emp,
            "rasio_m2_m1": ratio, "dev_pct": verdict["dev_pct"], "ok": verdict["ok"],
            "reasons": verdict["reasons"], "gate_pct_at_target": gate_pct,
            "obs_impact_med_pct": obs["impact_med"],
            "obs_impact_at_target_pct": obs["impact_at_target"],
            "n_obs": obs["n_used"], "n_points": depth_from_logs_out["n_points"]}


def impact_estimate(usd_entry, usd_exit, depth_usd, fee_pct=FEE_DEFAULT):
    """Impact + biaya ENTRY dan EXIT (sadar-desimal). None = tak bisa dihitung.

    `impact` = satu sisi; `cost` = fee + impact sisi itu. Dipakai C4 sebagai
    angka shadow untuk lane; gate tetap memakai rumus R1 sampai lolos OOS.
    """
    out = {"depth_usd": impact._pos(depth_usd), "fee_pct": money.D(fee_pct)}
    for tag, usd in (("entry", usd_entry), ("exit", usd_exit)):
        d = out["depth_usd"]
        imp = impact.impact_pct(usd, d)
        out[f"impact_{tag}_pct"] = imp
        out[f"cost_{tag}_pct"] = None if imp is None else money.D(fee_pct) + imp
    return out
