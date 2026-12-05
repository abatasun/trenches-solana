# -*- coding: utf-8 -*-
"""onchain_price.py — harga pool 4663 dari rantai (C2), read-only.

Alur satu harga:
  1. `resolve_kind(pool)`      : 66 char -> v4 (StateView.getSlot0), 42 char -> v3 (slot0())
  2. `slot0_words(raw)`        : sqrtPriceX96 + tick (signed)
  3. orientasi base↔currency0  : v3 pakai `token0()` dari pool, v4 pakai aturan urut alamat
  4. `price_from_pool(...)`    : P_raw=(sqrt/2^96)^2 -> harga manusia -> USD (anchor ETH/USD
                                 untuk quote native/WETH, 1 untuk USDG)
  5. `tick_crosscheck(...)`    : jalur kedua 1.0001^tick harus sepakat (≤ 1 tick = 0,01 %)

Fail-closed: anchor hilang / quote tak dikenal / slot0 kosong -> `px_usd = None` dan
`money.price_ok(None, …)` = False. Tidak pernah "menganggap sama".

`getLiquidity` SENGAJA tidak dipakai (2 pool beda mengembalikan nilai nyaris identik
→ lens fork RH belum tervalidasi; lihat rancangan §1.5e).
"""
import time
from decimal import Decimal, localcontext

from regime import abi, money
from regime.abi import selector

STATEVIEW = "0xf3334192d15450cdd385c8b70e03f9a6bd9e673b"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
WETH = "0x0bd7d308f8e1639fab988df18a8011f41eacad73"
ZERO = "0x" + "0" * 40

PRICE_TTL_S = 15.0
MAX_TICK_DEV_PCT = "0.05"          # sqrt vs tick: terukur ≤ 0,0087 %; 0,05 % = margin ~5x

SEL_GET_SLOT0 = selector("getSlot0(bytes32)")
SEL_SLOT0 = selector("slot0()")
SEL_TOKEN0 = selector("token0()")

__all__ = ["STATEVIEW", "USDG", "WETH", "ZERO", "PRICE_TTL_S", "MAX_TICK_DEV_PCT",
           "PriceCache", "resolve_kind", "classify_quote", "slot0_words",
           "px_base_in_quote", "price_from_pool", "tick_crosscheck", "read_slot0",
           "read_pool_price", "pool_tokens", "resolve_base_quote", "price_verdict"]


def resolve_kind(pool):
    """'v4' (bytes32 poolId) atau 'v3' (alamat pool). Panjang lain = ValueError."""
    p = (pool or "").strip().lower()
    if len(p) == 66 and p.startswith("0x"):
        return "v4"
    if len(p) == 42 and p.startswith("0x"):
        return "v3"
    raise ValueError(f"pool bukan 42/66 char: {len(p)}")


def classify_quote(addr):
    a = (addr or "").lower()
    if a == USDG:
        return "usdg"
    if a in (WETH, ZERO):
        return "eth"
    return "other"


def slot0_words(raw):
    """(sqrtPriceX96, tick, lpFee|None) dari balasan getSlot0/slot0."""
    if not isinstance(raw, str):
        raise ValueError(f"slot0 bukan hex string: {type(raw).__name__}")
    h = raw[2:] if raw[:2].lower() == "0x" else raw
    if len(h) < 130:
        raise ValueError(f"slot0 kosong/rusak ({len(h)} char hex)")
    sqrt = int(h[:64], 16)
    tick = int.from_bytes(bytes.fromhex(h[64:128]), "big", signed=True)
    lp = int(h[128:192], 16) if len(h) >= 192 else None
    return sqrt, tick, lp


def read_slot0(view, pool, kind=None):
    """Baca slot0 via StateView (v4) atau pool (v3). Kembalikan (sqrt, tick, lpFee)."""
    k = kind or resolve_kind(pool)
    if k == "v4":
        raw = view.eth_call(STATEVIEW, SEL_GET_SLOT0 + pool[2:])
    else:
        raw = view.eth_call(pool, SEL_SLOT0)
    return slot0_words(raw)


def token0_of(view, pool):
    """Alamat token0 sebuah pool v3 (untuk menentukan orientasi harga)."""
    from regime.abi import addr_word
    return addr_word(view.eth_call(pool, SEL_TOKEN0), 0)


def px_base_in_quote(px_raw01, dec0, dec1, base_is_c0):
    """Harga manusia currency0 dalam currency1, dibalik bila base = currency1.

    `px_raw01` = amount1_raw/amount0_raw = (sqrtPriceX96/2^96)^2.
    """
    with localcontext() as ctx:
        ctx.prec = money._PREC
        h01 = money.D(px_raw01) * (Decimal(10) ** (int(dec0) - int(dec1)))
        if base_is_c0:
            return h01
        if h01 == 0:
            raise ValueError("harga 0 tidak bisa dibalik")
        return Decimal(1) / h01


def pool_tokens(view, pool, kind):
    """Pasangan token pool. v3: (token0, token1) dari RANTAI (otoritatif).

    v4: `None` — poolId bytes32 tidak bisa diurai balik jadi pasangan currency,
    jadi kurasi v4 wajib menyuplai hint dari luar (state/jurnal).
    """
    if resolve_kind(pool) != "v3":
        return None
    t0 = abi.addr_word(view.eth_call(pool, abi.selector("token0()")), 0)
    t1 = abi.addr_word(view.eth_call(pool, abi.selector("token1()")), 0)
    return (t0, t1)


def _is_addr(a):
    a = str(a or "")
    return len(a) == 42 and a.lower().startswith("0x")


def resolve_base_quote(kind, base_token, quote_hint, onchain_tokens=None):
    """(quote_addr, base_is_c0) — dua jalur independen, sengaja bisa dibandingkan.

    v3 : token0/token1 dari rantai = otoritas; base wajib salah satunya (kalau tidak -> gagal).
    v4 : aturan Uniswap currency0 < currency1; quote dari hint (default native ETH 0x0).
    """
    b = str(base_token).lower()
    if kind == "v3":
        if not onchain_tokens:
            raise ValueError("v3: butuh (token0, token1) dari rantai -> fail-closed")
        t0 = str(onchain_tokens[0]).lower()
        t1 = str(onchain_tokens[1]).lower()
        if b == t0 and b != t1:
            return (t1, True)
        if b == t1:
            return (t0, False)
        raise ValueError("token bukan bagian pool v3 -> fail-closed")
    if quote_hint is not None and not _is_addr(quote_hint):
        raise ValueError("quote_hint bukan alamat -> fail-closed")
    q = str(quote_hint).lower() if _is_addr(quote_hint) else ZERO
    return (q, int(b, 16) < int(q, 16))


def _quote_factor(quote_kind, anchor_eth_usd):
    if quote_kind == "usdg":
        return Decimal(1)
    if quote_kind == "eth":
        return None if anchor_eth_usd is None else money.D(anchor_eth_usd)
    return None


def _dec_currency_order(dec_base, dec_quote, base_is_c0):
    """(dec0, dec1) urutan CURRENCY0/CURRENCY1 dari pasangan (dec_base, dec_quote).

    px_base_in_quote & money.price_from_tick mengambil decimals urutan currency
    (currency0, currency1) — BUKAN urutan base/quote. Salah urut -> tanda
    eksponen kebalik -> galat 10^(2*(dec0-dec1)) (kasus 18/6: 1e24).
    """
    return (dec_base, dec_quote) if base_is_c0 else (dec_quote, dec_base)


def price_from_pool(sqrt_price_x96, tick, dec_base, dec_quote, base_is_c0,
                    anchor_eth_usd, quote_kind, max_tick_dev_pct=MAX_TICK_DEV_PCT):
    """Harga pool -> dict (harga quote + harga USD + silang-cek jalur tick)."""
    p_raw = money.raw_price_from_sqrt(sqrt_price_x96)
    dec0, dec1 = _dec_currency_order(dec_base, dec_quote, base_is_c0)
    px_q = px_base_in_quote(p_raw, dec0, dec1, base_is_c0)
    factor = _quote_factor(quote_kind, anchor_eth_usd)
    px_usd = None if factor is None else px_q * factor
    tc = tick_crosscheck(sqrt_price_x96, tick, dec_base, dec_quote, base_is_c0,
                         max_tick_dev_pct)
    return {"px_base_in_quote": px_q, "quote_kind": quote_kind, "px_usd": px_usd,
            "tick_px": tc["px_tick"], "tick_px_usd": (None if factor is None
                                                      else tc["px_tick"] * factor),
            "tick_dev_pct": tc["dev_pct"], "tick_ok": tc["ok"]}


def tick_crosscheck(sqrt_price_x96, tick, dec_base, dec_quote, base_is_c0,
                    max_dev_pct=MAX_TICK_DEV_PCT):
    """Jalur sqrt vs jalur tick. `tick` Uniswap = FLOOR → sepakat maks 1 tick (0,01 %)."""
    p_raw = money.raw_price_from_sqrt(sqrt_price_x96)
    dec0, dec1 = _dec_currency_order(dec_base, dec_quote, base_is_c0)
    px_sqrt = px_base_in_quote(p_raw, dec0, dec1, base_is_c0)
    h01_tick = money.price_from_tick(tick, dec0, dec1)
    px_tick = px_base_in_quote_from_h01(h01_tick, base_is_c0)
    dev = money.dev_pct(px_sqrt, px_tick)
    return {"px_sqrt": px_sqrt, "px_tick": px_tick, "dev_pct": dev,
            "ok": dev is not None and abs(dev) <= money.D(max_dev_pct)}


def px_base_in_quote_from_h01(h01, base_is_c0):
    with localcontext() as ctx:
        ctx.prec = money._PREC
        if base_is_c0:
            return money.D(h01)
        if h01 == 0:
            raise ValueError("harga 0 tidak bisa dibalik")
        return Decimal(1) / money.D(h01)


class PriceCache:
    """Cache harga per-pool dengan TTL (default 15 s) — mengurangi beban RPC rapuh."""

    def __init__(self, ttl_s=PRICE_TTL_S, clock=time.monotonic):
        self.ttl_s = float(ttl_s)
        self.clock = clock
        self._d = {}

    def get(self, key, now=None):
        ts, val = self._d.get(key, (None, None))
        if ts is None:
            return None
        t = self.clock() if now is None else float(now)
        return val if (t - ts) <= self.ttl_s else None

    def put(self, key, val, now=None):
        self._d[key] = (self.clock() if now is None else float(now), val)

    def clear(self):
        self._d.clear()

    def size(self):
        return len(self._d)


def price_verdict(px_usd=None, dev_hard_pct=None, dev_usd_pct=None, tick_ok=True,
                  agree=True, label_hard="ETH-terms", max_dev_hard="1.0",
                  max_dev_usd="2.0"):
    """Keputusan satu harga — DUA LAPIS.

    HARD (gagal -> fail-closed): harga kosong; sqrt vs tick tak sepakat; base/quote
    hasil dua jalur tak sepakat; atau dev pada satuan quote (ETH-terms / USD-terms)
    > `max_dev_hard`.

    ADVISORY (warn saja): dev `px_usd` vs `priceUsd` DexScreener > `max_dev_usd`.
    Alasan (bukti live 2026-10-10 di 4663): saat pool bergerak cepat, `priceUsd`
    DS tertinggal ~2,8-3,8% sementara `priceNative` DS + baca on-chain sepakat
    sampai 0,07%. Menjadikan priceUsd sebagai HARD = false FAIL.
    """
    reasons = []
    if px_usd is None:
        reasons.append("harga kosong")
    if not tick_ok:
        reasons.append("sqrt vs tick tak sepakat")
    if not agree:
        reasons.append("base/quote tak sepakat (dua jalur)")
    if dev_hard_pct is None:
        reasons.append(f"tak ada pemeriksaan {label_hard}")
    elif abs(money.D(dev_hard_pct)) > money.D(max_dev_hard):
        reasons.append(f"dev {label_hard} {float(dev_hard_pct):+.2f}% > {max_dev_hard}%")
    warn = None
    if not reasons and dev_usd_pct is not None and abs(money.D(dev_usd_pct)) > money.D(max_dev_usd):
        warn = f"priceUsd DS {float(dev_usd_pct):+.2f}% (DS lambat; HARD {label_hard} lolos)"
    return {"ok": not reasons, "reasons": reasons, "warn": warn}


def read_pool_price(view, pool, base_token, quote_addr, dec_base, dec_quote,
                    anchor_eth_usd, cache=None):
    """Baca harga satu pool pada block yang dipin `view`.

    `view` = objek apa pun dengan `eth_call(to, data)` + `block_number` (PinnedView / fake).
    """
    kind = resolve_kind(pool)
    key = (pool.lower(), kind, str(base_token).lower())
    if cache is not None:
        hit = cache.get(key)
        if hit is not None:
            out = dict(hit)
            out["cache_hit"] = True
            return out
    if kind == "v3":
        c0 = token0_of(view, pool)
    else:                                    # v4: currency0 < currency1 (urut alamat)
        c0 = (base_token.lower() if int(base_token, 16) < int(quote_addr, 16)
              else quote_addr.lower())
    base_is_c0 = c0.lower() == str(base_token).lower()
    sqrt, tick, lp = read_slot0(view, pool, kind)
    d = price_from_pool(sqrt, tick, dec_base, dec_quote, base_is_c0,
                        anchor_eth_usd, classify_quote(quote_addr))
    out = {"pool": pool.lower(), "kind": kind, "base_token": str(base_token).lower(),
           "quote_addr": str(quote_addr).lower(), "block": getattr(view, "block_number", None),
           "sqrtPriceX96": sqrt, "tick": tick, "lpFee": lp,
           "base_is_c0": base_is_c0, "cache_hit": False}
    out.update(d)
    if cache is not None:
        cache.put(key, out)
    return out
