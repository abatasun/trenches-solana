# -*- coding: utf-8 -*-
"""money.py — aritmetika uang EXACT untuk lane regime (C1).

Prinsip (konsep user): uang/token TIDAK dihitung dengan float.
  * nominal manusia  -> Decimal
  * unit on-chain    -> int (raw, hasil `to_units`)
  * float hanya boleh muncul di BATAS (respons API), langsung dikonversi `D()`.

Dua jalur harga independen (dipakai untuk saling cek, bukan saling ganti):
  sqrt_price_to_price()  : P_raw = (sqrtPriceX96 / 2^96)^2
  price_from_tick()      : P_raw = 1.0001^tick

Modul ini MURNI: tanpa I/O, tanpa RPC, tanpa menyentuh konteks Decimal global
(semua perhitungan presisi memakai `localcontext`).
"""
from decimal import Decimal, InvalidOperation, localcontext

__all__ = [
    "D", "validate_decimals", "to_units", "from_units",
    "raw_price_from_sqrt", "sqrt_price_to_price", "price_from_tick",
    "dev_pct", "price_ok", "usd_price", "amount_usd",
]

# Presisi internal: jauh di atas 28 (default) supaya `1.0001**tick` (tick ~1e5)
# dan pembagian 2^96 tidak kehilangan digit. Konteks global TIDAK diubah.
_PREC = 60
# WAJIB Decimal(2 ** 96) dari int — JANGAN Decimal(2) ** 96: perpangkatan tunduk
# pada konteks (prec=28 default) sehingga 2^96 (29 digit) dibulatkan dan harga
# meleset ~1e-19 relatif. Konstruksi dari int bersifat exact.
_Q96 = Decimal(2 ** 96)

DECIMALS_MIN = 1
DECIMALS_MAX = 36


def D(x):
    """Konversi batas -> Decimal. Float HANYA masuk lewat str() supaya tidak
    mewarisi galat biner (mis. 0.1 -> Decimal('0.1'), bukan 0.1000000000000000055)."""
    if isinstance(x, Decimal):
        return x
    if isinstance(x, bool):
        raise ValueError("bool bukan nilai uang")
    if isinstance(x, int):
        return Decimal(x)
    if isinstance(x, float):
        return Decimal(str(x))
    try:
        return Decimal(str(x).strip())
    except InvalidOperation as e:
        raise ValueError(f"bukan angka: {x!r}") from e


def validate_decimals(d):
    """Desimal token: harus int 1..36.

    0 ditolak secara sengaja: `eth_call` ke kontrak non-ERC20 mengembalikan 0x
    (int 0) — memperlakukannya sebagai "0 desimal" akan MENYEMBUNYIKAN salah
    skala. Kalau sebuah token memang 0 desimal, itu harus di-override eksplisit
    dari metadata terverifikasi, bukan lolos diam-diam.
    """
    if isinstance(d, bool) or not isinstance(d, int):
        raise ValueError(f"decimals harus int, dapat {type(d).__name__}: {d!r}")
    if not (DECIMALS_MIN <= d <= DECIMALS_MAX):
        raise ValueError(f"decimals {d} di luar rentang {DECIMALS_MIN}..{DECIMALS_MAX}")
    return d


def to_units(x, decimals, rounding=None):
    """Nominal manusia -> unit raw (int). Tanpa `rounding`, pecahan yang tidak
    bisa diwakili = ERROR (fail-closed), bukan dibulatkan diam-diam."""
    d = validate_decimals(decimals)
    with localcontext() as ctx:
        ctx.prec = _PREC
        scaled = D(x).scaleb(d)
        if rounding is None:
            if scaled != scaled.to_integral_value():
                raise ValueError(f"{x} tidak bisa diwakili {d} desimal (pecahan hilang)")
            return int(scaled)
        return int(scaled.to_integral_value(rounding=rounding))


def from_units(u, decimals):
    """Unit raw -> nominal manusia (Decimal)."""
    d = validate_decimals(decimals)
    with localcontext() as ctx:
        ctx.prec = _PREC
        return Decimal(int(u)).scaleb(-d)


def raw_price_from_sqrt(sqrt_price_x96):
    """P_raw = (sqrtPriceX96 / 2^96)^2 = amount1_raw / amount0_raw."""
    with localcontext() as ctx:
        ctx.prec = _PREC
        return (Decimal(int(sqrt_price_x96)) / _Q96) ** 2


def sqrt_price_to_price(sqrt_price_x96, dec0, dec1):
    """Harga currency0 dinyatakan dalam currency1, satuan MANUSIA.

    P_manusia = P_raw * 10^(dec0 - dec1)
    """
    d0, d1 = validate_decimals(dec0), validate_decimals(dec1)
    with localcontext() as ctx:
        ctx.prec = _PREC
        return raw_price_from_sqrt(sqrt_price_x96) * (Decimal(10) ** (d0 - d1))


def price_from_tick(tick, dec0=18, dec1=18):
    """Jalur kedua: P_raw = 1.0001^tick (Uniswap v3/v4). Harus sepakat dengan
    sqrt_price_to_price() pada rentang tick mana pun."""
    d0, d1 = validate_decimals(dec0), validate_decimals(dec1)
    with localcontext() as ctx:
        ctx.prec = _PREC
        return (Decimal("1.0001") ** int(tick)) * (Decimal(10) ** (d0 - d1))


def dev_pct(a, b):
    """Deviasi relatif b terhadap a, dalam PERSEN. None bila salah satu None
    atau a == 0 (tidak bisa dihitung -> pemanggil wajib fail-closed)."""
    if a is None or b is None:
        return None
    with localcontext() as ctx:
        ctx.prec = _PREC
        da, db = D(a), D(b)
        if da == 0:
            return None
        return (db - da) / da * Decimal(100)


def price_ok(ref, test, max_dev_pct):
    """Gate fail-closed: True hanya bila deviasi bisa dihitung DAN <= ambang.
    Harga hilang/nol = TOLAK (bukan "anggap sama")."""
    d = dev_pct(ref, test)
    if d is None:
        return False
    return abs(d) <= D(max_dev_pct)


def usd_price(px_quote_per_base, quote_usd):
    """Harga USD sebuah token = (quote per base) * (USD per quote).

    Dipakai karena pool di 4663 banyak yang quote-nya native ETH (0x0) atau
    WETH, sehingga perlu anchor ETH/USD terpisah."""
    with localcontext() as ctx:
        ctx.prec = _PREC
        return D(px_quote_per_base) * D(quote_usd)


def amount_usd(amount_raw, decimals, px_usd):
    """Nilai USD dari sejumlah unit raw pada harga USD per unit manusia."""
    with localcontext() as ctx:
        ctx.prec = _PREC
        return from_units(amount_raw, decimals) * D(px_usd)


# ---------- [K104 23/10] TIER SIZING + TP per mcap entry ----------
def sizing_tier(cfg, mcap_usd):
    """[K104] (size_usd, tp_pct) utk mcap entry; None = DI BAWAH tier terkecil.

    Murni + testable. cfg.sizing_tiers = tuple ambang BAWAH naik, terurut;
    ambil tier TERAKHIR yg ambangnya <= mcap (ambil tier terbesar yang sah).
    mcap <= 0 / None → tier terkecil (konservatif; gate mcap spesifik regime
    tetap jalan terpisah).
    """
    tiers = tuple(getattr(cfg, "sizing_tiers", ()) or ())
    if not tiers:
        return None
    tiers = sorted(tiers, key=lambda t: float(t[0]))
    m = None
    try:
        m = float(mcap_usd)
    except (TypeError, ValueError):
        m = None
    lo = float(tiers[0][0])
    if m is None or m <= 0:
        return (float(tiers[0][1]), float(tiers[0][2]))
    if m < lo:
        return None                      # di bawah ambang terkecil → tidak entry
    sel = tiers[0]
    for t in tiers:
        if m >= float(t[0]):
            sel = t
    return (float(sel[1]), float(sel[2]))


# ---------- [K131 04/11] trail tier per mcap entry (opsi a) ----------
def trail_tier_pct_for(cfg, mcap_usd, trail_lane_pct):
    """Trail (%) utk posisi BARU: tier besar (mcap >= ambang) memakai trail
    lebih rapat; sisanya = trail lane. Murni + testable, tanpa I/O.

    Return None bila fitur off / mcap di bawah ambang / mcap tak valid /
    trail lane tidak aktif (None) — caller lalu memakai perilaku lama.
    Bila trail tier >= trail lane, kembalikan trail lane (tier TIDAK pernah
    melonggarkan; jadi rollback hanya mengubah posisi tier besar).
    """
    if not getattr(cfg, "trail_tier_enabled", False):
        return None
    if trail_lane_pct is None:
        return None
    try:
        thr = float(getattr(cfg, "trail_tier_min_mcap", 0.0))
    except (TypeError, ValueError):
        return None
    m = None
    try:
        m = float(mcap_usd)
    except (TypeError, ValueError):
        m = None
    if m is None or m < thr:
        return None
    try:
        lane = float(trail_lane_pct)
        tier = float(getattr(cfg, "trail_tier_pct", lane))
    except (TypeError, ValueError):
        return None
    return lane if tier >= lane else tier
