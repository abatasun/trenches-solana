# -*- coding: utf-8 -*-
"""impact.py — C4: price impact + KEDALAMAN POOL YANG DIVALIDASI (murni, tanpa I/O).

Latar (audit presisi 10/10): ENTRY/EXIT lane regime memakai SATU sumber kedalaman
(`liquidity.usd` dari API) untuk `est_impact`/`entry_cost_pct`. Konsep user:
"jangan andalkan satu sumber harga atau satu metode kalkulasi saja".

C4 menuntut SATU SUMBER LAGI yang independen, dan baru boleh dipakai kalau dua
metode itu SEPAKAT:

  M1  API    : `liquidity.usd` (DexScreener)                  -> depth_api
  M2  RANTAI : replay log `Swap` -> impact TEREALISASI        -> depth_emp

Bukti live 10/10 (§1.5e rancangan C, diperkuat probe C4):
  * `getLiquidity(bytes32)` v4 mengembalikan **2,9277e22** untuk 4 pool BERBEDA
    (beda relatif ~1e-9) -> lens fork RH belum tervalidasi -> TIDAK DIPAKAI.
  * `liquidity()` v3 = 1,4292e18 pada pool dengan sqrt=1,487e24 -> tidak
    konsisten dengan x=L/sqrtP (imbal hasil absurd) -> juga TIDAK DIPAKAI.
  Jadi M2 (log Swap) = satu-satunya sumber kedalaman rantai yang sah.

Relasi impact SENGAJA sama dengan R1/K33 supaya tidak mengubah keputusan:
    impact_pct      = notional_usd / (2 * depth_usd) * 100
    all_in_cost_pct = fee_pct + impact_pct            (fee dasar 0,3 %)

Modul ini MURNI: tidak menyentuh jaringan, file, atau konteks Decimal global.
Fail-closed: kedalaman hilang / 0 / tak sepakat -> `None`/`ok=False`, TIDAK
pernah "dianggap sama".
"""
from __future__ import annotations

from decimal import Decimal, localcontext

from regime import abi, money

__all__ = [
    "SWAP_V3_TOPIC", "SWAP_V4_TOPIC", "FEE_PCT_DEFAULT", "MAX_DEPTH_DEV_PCT",
    "impact_pct", "all_in_cost_pct", "depth_from_impact", "decode_swap_v3",
    "decode_swap_v4", "decode_swap", "sort_swaps", "points_from_swaps",
    "implied_depths", "depth_verdict", "impact_verdict",
]

# topik log Swap (v3 dan v4 punya signature BERBEDA — jumlah argument beda)
SWAP_V3_TOPIC = "0x" + abi.keccak256(
    b"Swap(address,address,int256,int256,uint160,uint128,int24)").hex()
SWAP_V4_TOPIC = "0x" + abi.keccak256(
    b"Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)").hex()

FEE_PCT_DEFAULT = "0.3"      # fee pool dasar (kajian O2) — bukan quote aktual
MAX_DEPTH_DEV_PCT = "50"     # M1 vs M2 boleh beda 2x; di luar itu = tak tervalidasi


def _D(x):
    return money.D(x)


def _pos(x):
    """Angka positif atau None (0/None/negatif = tak bisa dipakai -> fail-closed)."""
    if x is None:
        return None
    try:
        d = _D(x)
    except (ValueError, ArithmeticError):
        return None
    return d if d > 0 else None


def impact_pct(notional_usd, depth_usd):
    """Estimasi price impact (%). `None` bila notional/kedalaman tidak sah."""
    n, dep = _pos(notional_usd), _pos(depth_usd)
    if n is None or dep is None:
        return None
    with localcontext() as ctx:
        ctx.prec = money._PREC
        return n / (dep * Decimal(2)) * Decimal(100)


def all_in_cost_pct(notional_usd, depth_usd, fee_pct=FEE_PCT_DEFAULT, legs=2):
    """Biaya all-in (%) = fee + `legs` x impact.

    `legs=2` (DEFAULT, kompatibilitas R1/K33) = BOLAK-BALIK (entry + exit):
        cost = 0.3 + 2*impact   dan   impact = notional/(2*depth)*100
        -> suku impact = notional/depth*100 = formula lama engine
           `0.3 + usd/liq*100`  (terbukti di tes numerik).
    `legs=1` = SATU SISI (dipakai C4 untuk menilai entry ATAU exit sendiri).
    `None` bila impact tak bisa dihitung (fail-closed).
    """
    imp = impact_pct(notional_usd, depth_usd)
    if imp is None:
        return None
    return _D(fee_pct) + _D(legs) * imp


def depth_from_impact(notional_usd, impact_pct_value):
    """Kebalikan relasi impact -> kedalaman efektif (USD). None bila impact<=0."""
    n, imp = _pos(notional_usd), _pos(impact_pct_value)
    if n is None or imp is None:
        return None
    with localcontext() as ctx:
        ctx.prec = money._PREC
        return n * Decimal(100) / (imp * Decimal(2))


# ---------------------------------------------------------------- dekode log
def _data_words(log):
    d = (log or {}).get("data") or ""
    h = d[2:] if d[:2].lower() == "0x" else d
    if len(h) % 64 or not h:
        raise ValueError(f"data log bukan kelipatan 32 byte ({len(h)} hex)")
    return [h[i:i + 64] for i in range(0, len(h), 64)]


def _i(w):
    return int.from_bytes(bytes.fromhex(w), "big", signed=True)


def _u(w):
    return int(w, 16)


def decode_swap_v3(log):
    """Swap v3: (amount0 int256, amount1 int256, sqrtPriceX96, liquidity, tick)."""
    w = _data_words(log)
    if len(w) < 5:
        raise ValueError(f"Swap v3 butuh 5 word, dapat {len(w)}")
    return {"kind": "v3", "amount0": _i(w[0]), "amount1": _i(w[1]),
            "sqrtPriceX96": _u(w[2]), "liquidity": _u(w[3]), "tick": _i(w[4]),
            "fee": None, "blockNumber": int((log or {}).get("blockNumber", "0x0"), 16),
            "txIndex": int((log or {}).get("transactionIndex", "0x0"), 16),
            "logIndex": int((log or {}).get("logIndex", "0x0"), 16)}


def decode_swap_v4(log):
    """Swap v4 (PoolManager): int128,int128,uint160,uint128,int24,uint24."""
    w = _data_words(log)
    if len(w) < 6:
        raise ValueError(f"Swap v4 butuh 6 word, dapat {len(w)}")
    return {"kind": "v4", "amount0": _i(w[0]), "amount1": _i(w[1]),
            "sqrtPriceX96": _u(w[2]), "liquidity": _u(w[3]), "tick": _i(w[4]),
            "fee": _u(w[5]), "blockNumber": int((log or {}).get("blockNumber", "0x0"), 16),
            "txIndex": int((log or {}).get("transactionIndex", "0x0"), 16),
            "logIndex": int((log or {}).get("logIndex", "0x0"), 16)}


def decode_swap(log, kind=None):
    """Pilih dekoder dari topik/panjang data. TIDAK menebak: kind eksplisit > topik."""
    topics = (log or {}).get("topics") or []
    t0 = str(topics[0]).lower() if topics else ""
    if kind == "v3" or (kind is None and t0 == SWAP_V3_TOPIC):
        return decode_swap_v3(log)
    if kind == "v4" or (kind is None and t0 == SWAP_V4_TOPIC):
        return decode_swap_v4(log)
    # tanpa topik: panjang data yang menentukan (v3 5 word, v4 6 word)
    return decode_swap_v4(log) if len(_data_words(log)) >= 6 else decode_swap_v3(log)


def sort_swaps(swaps):
    """Urut eksekusi: block -> txIndex -> logIndex (harga 'sebelum' = swap sebelumnya)."""
    return sorted(swaps, key=lambda s: (s.get("blockNumber", 0), s.get("txIndex", 0),
                                        s.get("logIndex", 0)))


# ------------------------------------------------- impact terealisasi (M2)
def points_from_swaps(swaps, notionals_usd, invert=False, directions=None):
    """Rangkaian titik (harga sebelum/sesudah + notional) dari log Swap.

    `sqrtPriceX96` di event = harga SETELAH swap, jadi harga SEBELUM swap ke-i
    = harga sesudah swap ke-(i-1). Swap pertama dibuang (tidak ada pembanding) —
    itu sebabnya n titik = n_swap - 1.

    `invert=True` memakai 1/harga (impact relatif praktis sama untuk Δ kecil;
    dipakai bila orientasi base/quote dibalik).

    `directions` (opsional): arah tiap swap (+1/-1). Kalau diberikan, pasangan
    yang arahnya BERBEDA dibuang. Sebab: dua swap berlawanan arah (beli lalu
    jual) membuat |Δharga| = impact_beli + impact_jual, bukan impact satu swap —
    kalau tidak dibuang, kedalaman terukur jadi ~2x terlalu kecil (bias konservatif
    yang tidak terkendali).
    """
    sw = sort_swaps(list(swaps or []))
    nl = list(notionals_usd or [])
    if len(nl) != len(sw):
        raise ValueError(f"notional ({len(nl)}) != jumlah swap ({len(sw)})")
    if directions is not None and len(directions) != len(sw):
        raise ValueError(f"directions ({len(directions)}) != jumlah swap ({len(sw)})")
    out = []
    for i in range(1, len(sw)):
        if directions is not None and directions[i] != directions[i - 1]:
            continue
        s0, s1 = sw[i - 1], sw[i]
        a, b = money.raw_price_from_sqrt(s0["sqrtPriceX96"]), money.raw_price_from_sqrt(s1["sqrtPriceX96"])
        if invert:
            a = None if a == 0 else Decimal(1) / a
            b = None if b == 0 else Decimal(1) / b
        out.append({"px_before": a, "px_after": b, "notional_usd": _D(nl[i]),
                    "sqrt_before": s0["sqrtPriceX96"], "sqrt_after": s1["sqrtPriceX96"],
                    "blockNumber": s1.get("blockNumber")})
    return out


def _median(xs):
    if not xs:
        return None
    s = sorted(xs)
    n = len(s)
    mid = n // 2
    return s[mid] if n % 2 else (s[mid - 1] + s[mid]) / Decimal(2)


def implied_depths(points, min_notional_usd=None, target_usd=None):
    """Kedalaman efektif implisit dari titik-titik swap (M2).

    depth_i = notional_i * 100 / (2 * |Δharga_i|%)   [kebalikan relasi impact]

    Titik dengan Δharga = 0 (tak ada pergerakan terukur) atau harga 0 DIBUANG —
    keduanya akan menghasilkan kedalaman tak-hingga/absurd (fail-closed, bukan
    "pool sangat dalam"). Statistik memakai MEDIAN (tahan outlier 1 swap raksasa).
    `target_usd`: ambil juga swap yang notionalnya paling dekat target (skala $1.000).
    """
    mn = _D(min_notional_usd) if min_notional_usd is not None else None
    ds, n_skip, n_used = [], 0, 0
    nearest = None
    for p in (points or []):
        notional = _pos(p.get("notional_usd"))
        pb, pa = p.get("px_before"), p.get("px_after")
        if notional is None or pb in (None, 0) or pa in (None, 0):
            n_skip += 1
            continue
        if mn is not None and notional < mn:
            n_skip += 1
            continue
        with localcontext() as ctx:
            ctx.prec = money._PREC
            imp = abs(_D(pa) / _D(pb) - Decimal(1)) * Decimal(100)
        if imp == 0:
            n_skip += 1
            continue
        dep = depth_from_impact(notional, imp)
        if dep is None:
            n_skip += 1
            continue
        n_used += 1
        ds.append(dep)
        if target_usd is not None:
            gap = abs(notional - _D(target_usd))
            if nearest is None or gap < nearest[0]:
                nearest = (gap, dep, notional, imp)
    out = {"n": len(points or []), "n_used": n_used, "n_skip": n_skip,
           "depth_med": _median(ds),
           "depth_min": min(ds) if ds else None,
           "depth_max": max(ds) if ds else None,
           "depth_at_target": None if nearest is None else nearest[1],
           "notional_at_target": None if nearest is None else nearest[2],
           "impact_at_target": None if nearest is None else nearest[3]}
    return out


def observed_impact_pct(points, min_usd=None, max_usd=None, target_usd=None):
    """Impact TERUKUR (%), tanpa model: berapa persen harga bergerak untuk swap
    sebesar notional-nya. Pembanding BEBAS untuk estimasi gate.

    `min_usd`/`max_usd` menyaring skala (mis. hanya swap $300..$3.000 supaya
    sebanding dengan modal lane $1.000); di luar rentang -> dibuang.
    """
    lo = _D(min_usd) if min_usd is not None else None
    hi = _D(max_usd) if max_usd is not None else None
    tgt = _D(target_usd) if target_usd is not None else None
    imps, notionals, nearest = [], [], None
    for p in (points or []):
        n = _pos(p.get("notional_usd"))
        pb, pa = p.get("px_before"), p.get("px_after")
        if n is None or pb in (None, 0) or pa in (None, 0):
            continue
        if lo is not None and n < lo:
            continue
        if hi is not None and n > hi:
            continue
        with localcontext() as ctx:
            ctx.prec = money._PREC
            imp = abs(_D(pa) / _D(pb) - Decimal(1)) * Decimal(100)
        if imp == 0:
            continue
        imps.append(imp)
        notionals.append(n)
        if tgt is not None:
            gap = abs(n - tgt)
            if nearest is None or gap < nearest[0]:
                nearest = (gap, imp, n)
    return {"n_used": len(imps), "impact_med": _median(imps),
            "notional_med": _median(notionals),
            "impact_at_target": None if nearest is None else nearest[1],
            "notional_at_target": None if nearest is None else nearest[2],
            "gap_at_target": None if nearest is None else nearest[0]}


def depth_verdict(depth_api, depth_emp, max_dev_pct=MAX_DEPTH_DEV_PCT, label_api="API",
                  label_emp="log-swap"):
    """Dua sumber kedalaman SEPAKAT? Tidak -> depth TIDAK tervalidasi (fail-closed)."""
    a, b = _pos(depth_api), _pos(depth_emp)
    reasons = []
    if a is None:
        reasons.append(f"kedalaman {label_api} kosong/0")
    if b is None:
        reasons.append(f"kedalaman {label_emp} tidak terhitung")
    if reasons:
        return {"ok": False, "dev_pct": None, "reasons": reasons,
                "depth_api": depth_api, "depth_emp": depth_emp}
    dev = money.dev_pct(a, b)
    if dev is None or abs(dev) > _D(max_dev_pct):
        return {"ok": False, "dev_pct": dev,
                "reasons": [f"dev {label_api} vs {label_emp} "
                            f"{'tak terhitung' if dev is None else format(float(dev), '+.1f') + '%'}"
                            f" > {max_dev_pct}%"],
                "depth_api": depth_api, "depth_emp": depth_emp}
    return {"ok": True, "dev_pct": dev, "reasons": [],
            "depth_api": depth_api, "depth_emp": depth_emp}


def impact_verdict(notional_usd, depth_usd, cap_pct, depth_verdict_result=None,
                   fee_pct=FEE_PCT_DEFAULT, legs=2):
    """Keputusan impact satu sisi (ENTRY atau EXIT) — fail-closed dua lapis.

    Lapis 1: kedalaman harus TERVALIDASI (`depth_verdict_result.ok` True) — kalau
             pemanggil tidak menyuplai verdict, dianggap TIDAK tervalidasi.
    Lapis 2: impact harus bisa dihitung dan <= cap.
    """
    v = depth_verdict_result or {}
    if not v.get("ok"):
        return {"ok": False, "impact_pct": None, "cost_pct": None,
                "reasons": ["kedalaman tak tervalidasi (fail-closed)"] +
                           list(v.get("reasons") or [])}
    imp = impact_pct(notional_usd, depth_usd)
    if imp is None:
        return {"ok": False, "impact_pct": None, "cost_pct": None,
                "reasons": ["impact tak bisa dihitung"]}
    ok = abs(imp) <= _D(cap_pct)
    return {"ok": ok, "impact_pct": imp,
            "cost_pct": all_in_cost_pct(notional_usd, depth_usd, fee_pct, legs),
            "reasons": [] if ok else [f"impact {float(imp):.3f}% > cap {cap_pct}%"]}
