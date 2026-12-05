"""K99 (14/10) — higiene label exit jurnal regime.

Masalah yang diperbaiki: baris exit ditandai label manusia di kolom `msg`
("TP +40%"), padahal fill nyata bisa jauh dari level nominal (pre-K-P4:
343/395 baris ber-label TP punya realisasi <20%). Konsumen yang mengelompokkan
trade dari string msg bisa salah total (kasus 14/10: bucket `ec` salah krn
ts SELL dipakai sebagai waktu keputusan).

Solusi: label MESIN yang deterministik dari msg + persen nominal yang bisa
diuji. Dipakai (a) engine saat menulis jurnal (kolom `exit_reason`), (b) alat
analisis historis `tools/journal_labels.py` (semua snapshot jurnal, termasuk
baris lama), (c) unit test.
"""
from __future__ import annotations

import re

# Kode kanonik (stabil — dipakai di kolom jurnal & analisis; jangan diubah tanpa migrasi)
TP = "TP"                  # hit level TP (bisa bar, bisa exit-only)
SL = "SL"                  # stop-loss level
SL_LIVE = "SL_LIVE"        # SL dari watcher real-time K85 (di luar bar)
TRAIL = "TRAIL"            # trailing di jalur bar
TRAIL_LIVE = "TRAIL_LIVE"  # trailing dari watcher real-time K85
TP_LIVE = "TP_LIVE"        # [K133 04/11] TP dari watcher real-time K85 (intra-bar)
NOMFE_LIVE = "NOMFE_LIVE"  # [K134 04/11] posisi mati (bars>=2, MFE<10%) via K85
CUT_EARLY = "CUT_EARLY"    # cut-loss dini K45/K50
TIME = "TIME"              # timeout horizon bar
OTHER = "OTHER"            # tidak dikenali (jangan ditelan diam-diam)

CODES = (TP, SL, SL_LIVE, TRAIL, TRAIL_LIVE, TP_LIVE, NOMFE_LIVE, CUT_EARLY, TIME, OTHER)

_PCT = re.compile(r"([+-]?\d+(?:[.,]\d+)?)\s*%")
# K99b: angka nominal HARUS diambil dari dekat kata kuncinya. Contoh nyata jurnal:
#   "[K45] MFE 0% dari entry → cut-loss dini 12%"  → nominal 12 (bukan 0)
#   "[FIX54c 06/10] SL -35%"                       → nominal 35
_NUM = r"([+-]?\d+(?:[.,]\d+)?)\s*%"
_KEYNUM = {
    TP: re.compile(r"\bTP\b[^%]{0,16}?" + _NUM),
    SL: re.compile(r"\bSL\b[^%]{0,16}?" + _NUM),
    SL_LIVE: re.compile(r"\bSL\b[^%]{0,16}?" + _NUM),
    TRAIL: re.compile(r"trailing\s*" + _NUM),
    TRAIL_LIVE: re.compile(r"trailing\s*" + _NUM),
    TP_LIVE: re.compile(r"\bTP\b[^%]{0,16}?" + _NUM),
    CUT_EARLY: re.compile(r"cut-loss[^%]{0,24}?" + _NUM),
}
# Kode yang angka nominalnya = LEVEL harga → selisih vs realisasi bermakna.
# TRAIL/TRAIL_LIVE nominalnya PARAMETER aturan (bukan janji level) → gap tak dipakai.
LEVEL_CODES = (TP, SL, SL_LIVE, TP_LIVE, CUT_EARLY)


def classify_exit_reason(msg: str) -> str:
    """Label mesin dari msg exit. Fungsi murni (deterministik, tanpa I/O).

    Urutan cek penting: `cut-loss ... (MFE ...)` memuat 'SL'? tidak, tapi memuat
    angka %; dan 'K85 real-time SL' juga diawali 'K85' bukan 'SL' → dicek khusus.
    """
    m = (msg or "").strip()
    if not m:
        return ""
    m = re.sub(r"^(?:\[[^\]]*\]\s*)+", "", m)   # buang prefiks tag ("[SHADOW C] ", "[FIX55] ")
    low = m.lower()
    if "cut-loss" in low:
        return CUT_EARLY
    if low.startswith("k85 real-time sl") or "real-time sl" in low:
        return SL_LIVE
    if low.startswith("k85 real-time tp") or "real-time tp" in low:
        return TP_LIVE
    if low.startswith("k85 real-time nomfe") or "real-time nomfe" in low:
        return NOMFE_LIVE
    if low.startswith("k85 real-time trailing") or "real-time trailing" in low:
        return TRAIL_LIVE
    if low.startswith("tp") or re.match(r"^\s*tp\b", low):
        return TP
    if low.startswith("sl") or re.match(r"^\s*sl\b", low):
        return SL
    if low.startswith("trailing") or "trailing " in low:
        return TRAIL
    if low.startswith("timeout"):
        return TIME
    return OTHER


def nominal_label_pct(msg: str, code: str | None = None) -> float | None:
    """Persen nominal label pada level ('TP +40%' → 40.0; 'cut-loss dini 12%' → 12.0).

    K99b: angka dicari DEKAT kata kunci (bukan '%' pertama di string) supaya
    'MFE 0% dari entry → cut-loss dini 12%' tidak terbaca 0. Fallback: '%' pertama.
    None bila label tidak menyebut angka (mis. 'TP (exit-only)' historis).
    """
    m = msg or ""
    code = code or classify_exit_reason(m)
    rx = _KEYNUM.get(code)
    hit = rx.search(m) if rx else None
    if not hit:
        hit = _PCT.search(m)
    if not hit:
        return None
    try:
        return abs(float(hit.group(1).replace(",", ".")))
    except ValueError:
        return None


def label_gap_pp(outcome_pct: float | None, nominal_pct: float | None) -> float | None:
    """Selisih realisasi vs label nominal (poin persen, bertanda).

    TP nominal +40% dgn realisasi +0,4% → gap -39,6 pp (label menyesatkan bila
    gap besar). None bila salah satu sisi tidak ada.
    """
    if outcome_pct is None or nominal_pct is None:
        return None
    sign = 1.0
    nom = nominal_pct
    return round((outcome_pct - sign * nom), 2)


def is_misleading(outcome_pct: float | None, nominal_pct: float | None,
                  tol_pp: float = 10.0, code: str | None = None) -> bool:
    """True bila gap label vs realisasi > tol_pp (default 10 pp).

    Hanya bermakna utk kode ber-LEVEL (`LEVEL_CODES`): TP/SL/SL_LIVE/CUT_EARLY.
    TRAIL* nominalnya parameter aturan → selalu False (bukan label menyesatkan).
    """
    if code is not None and code not in LEVEL_CODES:
        return False
    g = label_gap_pp(outcome_pct, nominal_pct)
    return g is not None and abs(g) > tol_pp
