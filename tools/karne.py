"""KARNE — rapor 0-12 per token (inspirasi checklist viral @smurfypappa).

Semua item dinilai ya=1 / tidak=0 / None=TIDAK DINILAI (data tidak ada).
Item yang tidak dinilai dikeluarkan dari penyebut — skor dilaporkan sbg
X/Y + persen + padanan skala-12. OBSERVASIONAL: tidak mengubah keputusan
entry/exit (sama seperti LADS) — hanya laporan terstruktur di log.

Item (checklist standar):
 1. Likuiditas >= $30k                (snapshot.liquidity_usd)
 2. LP locked/burned                  (belum ada sumber -> None; future: GoPlus)
 3. Mint revoked                      (gmgn.renounced_mint)
 4. Freeze revoked                    (gmgn.renounced_freeze)
 5. Top-10 < 20% supply               (wallet.top10_concentration / gmgn.top10_holder_rate)
 6. Distribusi antar-wallet bersih    (belum ada sumber -> None; future: Bubblemaps)
 7. Dev tidak pernah rug              (gmgn.rug_ratio <= 0.1)
 8. Akun sosial > 1 minggu            (belum ada sumber -> None)
 9. Followers organik                 (belum ada sumber -> None)
10. Holder naik                       (holder history dari machine snapshots)
11. Volume >= 50% likuiditas          (snapshot.volume_usd vs liquidity_usd)
12. Cerita 1 kalimat                  (manusia — tidak dihitung)

Verdict (padanan skala-12, ambang situs aslinya):
 11-12 -> BESAR | 9-10 -> NORMAL | 7-8 -> KECIL | <=6 -> SKIP
"""
from __future__ import annotations

from typing import Any

# Ambang checklist (sengaja independen dari cfg gates — karne = laporan standar)
LIQ_MIN_USD = 30_000.0
TOP10_MAX = 0.20          # fraksi 0-1
DEV_RUG_MAX = 0.10        # rug_ratio <= ini = dev bersih
VOL_LIQ_RATIO = 0.5

VERDICT_BANDS = ((92.0, "BESAR"), (75.0, "NORMAL"), (58.0, "KECIL"), (0.0, "SKIP"))


def _yes(v: Any) -> int | None:
    """Normalisasi ke 1/0/None (True=1, False=0, None/missing=None)."""
    if v is None:
        return None
    return 1 if v else 0


def compute_karne(snap: Any, gmgn: dict | None = None,
                  wallet: dict | None = None,
                  holders_now: int | None = None,
                  holders_prev: int | None = None,
                  bubblemaps: dict | None = None) -> dict:
    """Hitung karne dari data yang tersedia. Pure function.

    snap  : MarketSnapshot (liquidity_usd, volume_usd)
    gmgn  : dict dari _gmgn_data() atau None
    wallet: dict dari _wallet_data() atau {}
    holders_now/prev: utk item 10 (dari history snapshot machine)
    bubblemaps: dict dari tools.bubblemaps_enrich.fetch_bubblemaps() atau None
                (log-only K-terbaru: mengisi item 'distribusi' bila ada data)
    """
    gmgn = gmgn or {}
    wallet = wallet or {}

    # top10: pakai Birdeye dulu, fallback GMGN (keduanya fraksi 0-1)
    top10 = wallet.get("top10_concentration")
    if top10 is None:
        top10 = gmgn.get("top10_holder_rate")

    # item 6 'distribusi': Bubblemaps log-only (K-terbaru). Prioritas:
    # data BM (top10% + kluster) -> 0/1; tanpa BM, fallback pola lama
    # (holder suspicious/bundle dari enrichment GMGN) bila tersedia.
    distribusi: int | None = None
    if bubblemaps:
        try:
            from tools.bubblemaps_enrich import karne_distribution_field
            distribusi = karne_distribution_field(bubblemaps)
        except Exception:
            distribusi = None
    if distribusi is None:
        badd = wallet.get("distribusi_bad")
        bsamp = wallet.get("distribusi_sampled")
        if badd is not None and bsamp and bsamp > 0:
            distribusi = 1 if (badd / bsamp) < 0.10 else 0

    # item 10: holder naik vs snapshot sebelumnya (keduanya harus ada)
    h_now = holders_now if holders_now is not None else wallet.get("holders")
    holders_grow: int | None = None
    if h_now is not None and holders_prev is not None:
        holders_grow = 1 if h_now > holders_prev else 0

    liq = float(snap.liquidity_usd or 0)
    vol = float(snap.volume_usd or 0)

    items: list[tuple[str, int | None]] = [
        ("liq>=30k", 1 if liq >= LIQ_MIN_USD else 0),
        ("LP_locked", None),                                   # future: GoPlus
        ("mint_revoked", _yes(gmgn.get("renounced_mint"))),
        ("freeze_revoked", _yes(gmgn.get("renounced_freeze"))),
        ("top10<20%", (1 if top10 is not None and top10 < TOP10_MAX else 0)
         if top10 is not None else None),
        ("distribusi", distribusi),                             # Bubblemaps (log-only K-terbaru) / fallback GMGN
        ("dev_bersih", (1 if gmgn.get("rug_ratio") is not None
                        and gmgn["rug_ratio"] <= DEV_RUG_MAX else 0)
         if gmgn.get("rug_ratio") is not None else None),
        ("sosial>1w", None),
        ("followers_organik", None),
        ("holder_naik", holders_grow),
        ("vol>=0.5x_liq", (1 if liq > 0 and vol >= VOL_LIQ_RATIO * liq else 0)
         if liq > 0 else None),
        ("cerita", None),                                      # manusia
    ]
    earned = sum(v for _, v in items if v == 1)
    assessed = sum(1 for _, v in items if v is not None)
    pct = (earned / assessed * 100) if assessed else 0.0
    equiv12 = round(pct * 12 / 100)
    verdict = next(label for floor, label in VERDICT_BANDS if pct >= floor)
    misses = [name for name, v in items if v == 0]
    unassessed = [name for name, v in items if v is None]
    return {"earned": earned, "assessed": assessed, "pct": pct,
            "equiv12": equiv12, "verdict": verdict,
            "misses": misses, "unassessed": unassessed,
            "items": items}


def format_karne(pool: str, k: dict) -> str:
    """Satu baris log: [KARNE] pool X/Y (pct%, ~equiv12/12) verdict | miss: ..."""
    miss = ",".join(k["misses"][:4]) + (f"+{len(k['misses'])-4}" if len(k["misses"]) > 4 else "")
    na = ",".join(k["unassessed"][:4]) + (f"+{len(k['unassessed'])-4}" if len(k["unassessed"]) > 4 else "")
    parts = [f"[KARNE] {pool[:10]} {k['earned']}/{k['assessed']} "
             f"({k['pct']:.0f}%, ~{k['equiv12']}/12) {k['verdict']}"]
    if miss:
        parts.append(f"gagal: {miss}")
    if na:
        parts.append(f"n/a: {na}")
    return " | ".join(parts)
