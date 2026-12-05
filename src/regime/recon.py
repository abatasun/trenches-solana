# -*- coding: utf-8 -*-
"""recon.py — C5: REKONSILIASI harga (murni, tanpa I/O).

Tiga pemeriksaan independen, dipakai lane dalam mode shadow dulu (gate tak diubah):

  1. `repro_verdict` : sampel sampler C3 dibaca ULANG pada block yang tercatat.
                       Bila tak identik -> sampler/arsip tidak reprodusibel.
  2. `fill_verdict`  : harga FILL (jurnal) vs harga POOL pada block itu.
                       > max_dev        -> SUSPECT (fill tak didukung pool)
                       > suspect_mult x median px_hist -> SUSPECT + CLAMP (guard A)
  3. `path_verdict`  : fill harus berada di dalam JALUR harga pool (N-Δ..N+Δ).
                       Di luar -> DI-LUAR-JALUR (fill tak pernah ada di pool).

Semua fungsi mengembalikan dict dengan `ok` + `verdict` + `reasons` supaya
konsumen bisa fail-closed tanpa menebak.
"""
from __future__ import annotations

from decimal import Decimal, localcontext

from regime import money

__all__ = ["dev_pct", "repro_verdict", "fill_verdict", "path_verdict", "summarize"]

MAX_REPRO_DEV_PCT = "0.01"
MAX_FILL_DEV_PCT = "1.0"
SUSPECT_MULT = "3"
PATH_TOL_PCT = "0.5"


def dev_pct(px_a, px_b):
    """Dev relatif (%) `a` terhadap `b`; None bila salah satu tak bisa dipakai."""
    a = _pos(px_a)
    b = _pos(px_b)
    if a is None or b is None:
        return None
    with localcontext() as ctx:
        ctx.prec = money._PREC
        return (Decimal(a) / Decimal(b) - Decimal(1)) * Decimal(100)


def _pos(x):
    if x is None:
        return None
    try:
        v = money.D(x)
    except (ValueError, TypeError, ArithmeticError):
        return None
    return None if v <= 0 else v


def repro_verdict(px_recorded, px_reread, max_dev_pct=MAX_REPRO_DEV_PCT):
    """Sampel jurnal C3 vs pembacaan ulang `eth_call` pada block tercatat."""
    d = dev_pct(px_reread, px_recorded)
    if d is None:
        return {"ok": False, "dev_pct": None, "verdict": "TAK-BISA",
                "reasons": ["harga tercatat / baca-ulang tidak tersedia"]}
    tol = _pos(max_dev_pct) or Decimal(0)
    if abs(d) > tol:
        return {"ok": False, "dev_pct": d, "verdict": "BEDA",
                "reasons": [f"baca-ulang beda {d:.6f}% > {tol}%"]}
    return {"ok": True, "dev_pct": d, "verdict": "IDENTIK", "reasons": []}


def fill_verdict(fill_px, px_pool, max_dev_pct=MAX_FILL_DEV_PCT, median_px_hist=None,
                 suspect_mult=SUSPECT_MULT):
    """Harga fill jurnal vs harga pool block yang sama. `clamp_px` = harga aman."""
    f, p = _pos(fill_px), _pos(px_pool)
    med = _pos(median_px_hist)
    if f is None or p is None:
        return {"ok": False, "dev_pct": None, "verdict": "TAK-BISA", "clamp_px": None,
                "reasons": ["fill / harga pool tidak tersedia"]}
    d = dev_pct(f, p)
    if med is not None and f > med * _pos(suspect_mult):
        return {"ok": False, "dev_pct": d, "verdict": "SUSPECT", "clamp_px": med,
                "reasons": [f"fill {f} > {suspect_mult}x median px_hist {med} (guard A)"]}
    tol = _pos(max_dev_pct) or Decimal(0)
    if abs(d) > tol:
        return {"ok": False, "dev_pct": d, "verdict": "SUSPECT", "clamp_px": p,
                "reasons": [f"fill menyimpang {d:.4f}% dari pool > {tol}%"]}
    return {"ok": True, "dev_pct": d, "verdict": "OK", "clamp_px": f, "reasons": []}


def path_verdict(fill_px, px_path, tol_pct=PATH_TOL_PCT):
    """Fill harus berada di dalam rentang harga pool sepanjang N-Δ..N+Δ."""
    f = _pos(fill_px)
    seq = [x for x in (_pos(v) for v in (px_path or [])) if x is not None]
    if f is None or len(seq) < 2:
        return {"ok": False, "verdict": "TAK-BISA", "lo": None, "hi": None,
                "reasons": ["fill / jalur harga tidak cukup"]}
    tol = _pos(tol_pct) or Decimal(0)
    lo, hi = min(seq), max(seq)
    lo_t = lo * (Decimal(1) - tol / Decimal(100))
    hi_t = hi * (Decimal(1) + tol / Decimal(100))
    if f < lo_t or f > hi_t:
        return {"ok": False, "verdict": "DI-LUAR-JALUR", "lo": lo, "hi": hi,
                "reasons": [f"fill {f} di luar jalur {lo}..{hi} (tol {tol}%)"]}
    return {"ok": True, "verdict": "OK", "lo": lo, "hi": hi, "reasons": []}


def summarize(items, dev_key="dev_pct"):
    """Ringkas daftar hasil: jumlah per verdict + dev terburuk (|dev| terbesar)."""
    out = {"n": 0, "n_invalid": 0, "verdict": {}, "n_ok": 0,
           "worst": None, "worst_abs_dev_pct": None}
    for it in (items or []):
        if not isinstance(it, dict):
            out["n_invalid"] += 1
            continue
        out["n"] += 1
        v = it.get("verdict") or "?"
        out["verdict"][v] = out["verdict"].get(v, 0) + 1
        if it.get("ok"):
            out["n_ok"] += 1
        d = _pos_abs(it.get(dev_key))
        if d is not None and (out["worst_abs_dev_pct"] is None or d > out["worst_abs_dev_pct"]):
            out["worst_abs_dev_pct"] = d
            out["worst"] = {k: (str(val) if isinstance(val, Decimal) else val)
                            for k, val in it.items()}
    return out


def _pos_abs(x):
    if x is None:
        return None
    try:
        return abs(money.D(x))
    except (ValueError, TypeError, ArithmeticError):
        return None
