# -*- coding: utf-8 -*-
"""[DIAG 07/10] Instrumentasi diagnosa entry/exit regime engine.

Sifat: ADITIF MURNI — hanya menulis baris CSV sendiri, TIDAK mengubah logika
strategi, tidak menyentuh state/journal bot selain field jejak `last_closed_pos`.

Tujuan: menjawab pertanyaan yang tidak bisa dijawab dari data dingin —
- apakah label "TP +40%" benar-benar dipicu bar yang menyentuh level TP?
- berapa basis `pos.price` vs `tp_px` saat itu (kelas K96 basis/unit)?
- harga mana yang akhirnya dijurnal: `tp_px` (bar) atau `_live_px` (K13b)?

Output: logs/regime_exit_diag.csv (header sekali, append-only).
"""
from __future__ import annotations

import csv
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WIB = timezone(timedelta(hours=7))

LIVE_DIAG = ROOT / "logs" / "regime_exit_diag.csv"


def _resolve_diag() -> Path:
    """Path output diagnosa.

    Urutan: REGIME_EXIT_DIAG_PATH (eksplisit) > file temp saat di bawah pytest
    > file live. Guard pytest [09/10]: tes (atau engine yang di-drive tes) TIDAK
    boleh mengotori log live — 35/66 baris live sebelumnya artefak tes
    (pos_price=0,001, dari jalur engine->log_exit yang tak ter-patch tes).
    """
    v = (os.environ.get("REGIME_EXIT_DIAG_PATH") or "").strip()
    if v:
        return Path(v)
    if os.environ.get("PYTEST_CURRENT_TEST") or ("pytest" in sys.modules):
        return Path(tempfile.gettempdir()) / "regime_exit_diag_pytest.csv"
    return LIVE_DIAG


DIAG = _resolve_diag()

COLS = [
    "ts_wib", "kind", "token16", "sym", "regime", "msg",
    "bar_ts", "bar_h", "bar_l", "bar_c",
    "pos_price", "tp_px", "sl_px", "tp_over_price", "bar_hit_tp",
    "live_px", "entry_px_used", "ev_price", "ev_pct", "ev_usd",
    "ev_src", "ev_price_raw", "ev_pct_raw", "fill_vs_raw_pct",
    "pool", "liq_usd", "pool_age_h", "bar_src",   # [B 07/10] identitas pool + sumber bar
    "flag",
]

# toleransi sanity (aditif; hanya untuk flag, bukan gate)
TP_MULT_TOL = 0.02
FILL_TOL = 0.005   # L2: fill vs harga keputusan >0,5% → tandai
MIGRATED = False   # L2: penanda migrasi header sekali per proses


def _now() -> str:
    return datetime.now(WIB).strftime("%Y-%m-%d %H:%M:%S")


def _num(x, nd: int = 10):
    try:
        if x is None:
            return ""
        return round(float(x), nd)
    except Exception:
        return ""


def _pool_of(st) -> str:
    """[B 07/10] pool yang benar-benar dilacak bot (identitas, bukan tebakan)."""
    try:
        return (getattr(st, "pool_address", "") or "")[:42]
    except Exception:
        return ""


def _age_h(st):
    """Umur pool (jam) — penanda basis dari pool basi/mati (kelas K20/K96)."""
    try:
        _c, _n = getattr(st, "pool_created_ts", None), getattr(st, "now_ts", None)
        if _c and _n:
            return round((float(_n) - float(_c)) / 3600.0, 1)
    except Exception:
        pass
    return ""


def _migrate_header() -> None:
    """[L2] File lama dgn kolom < COLS → arsipkan, lalu tulis ulang + padding ''.

    Aditif: baris lama TIDAK hilang, hanya kolom baru dikosongkan.
    """
    global MIGRATED
    if MIGRATED or not DIAG.exists():
        MIGRATED = True
        return
    MIGRATED = True
    try:
        with open(DIAG, "r", encoding="utf-8-sig", newline="") as f:
            hdr = ((f.readline() or "").strip().lstrip("\ufeff")).split(",")
            f.seek(0)
            old = list(csv.DictReader(f))
        if hdr == COLS:
            return
        bak = DIAG.with_name(DIAG.stem + "_legacy_%d%s" % (int(time.time()), DIAG.suffix))
        os.replace(DIAG, bak)
        with open(DIAG, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=COLS)
            w.writeheader()
            for r in old:
                w.writerow({c: r.get(c, "") for c in COLS})
        print("[diag] header lama dimigrasi (%d baris) -> %s" % (len(old), bak.name))
    except Exception as e:
        try:
            print("[diag] migrasi header gagal: %s" % str(e)[:60])
        except Exception:
            pass


def _append(row: dict) -> None:
    try:
        os.makedirs(DIAG.parent, exist_ok=True)
        _migrate_header()
        new = not DIAG.exists()
        with open(DIAG, "a", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=COLS)
            if new:
                w.writeheader()
            w.writerow({c: row.get(c, "") for c in COLS})
    except Exception as e:  # instrumentasi tidak boleh menjatuhkan engine
        try:
            print(f"[diag] gagal tulis {DIAG.name}: {str(e)[:60]}")
        except Exception:
            pass


def _bar_fields(bar):
    """bar: list[ts,o,h,l,c,v] ATAU objek Bar4H."""
    try:
        if isinstance(bar, (list, tuple)):
            return (_num(bar[0], 3), _num(bar[2]), _num(bar[3]), _num(bar[4]))
        return (_num(getattr(bar, "ts", None), 3), _num(getattr(bar, "high", None)),
                _num(getattr(bar, "low", None)), _num(getattr(bar, "close", None)))
    except Exception:
        return ("", "", "", "")


def log_exit(ev, st, pos_dict=None, bar=None, entry_px_used=None, live_px=None,
             ev_price_raw=None, ev_pct_raw=None, ev_src: str = "") -> None:
    """Catat diagnosa satu exit (SELL). Semua arg bersifat read-only.

    ev_price_raw/ev_pct_raw = harga & pct KEPUTUSAN strategi SEBELUM K13b
    menimpa (L2) → pembanding fill jurnal.
    """
    try:
        pos = pos_dict or {}
        b_ts, b_h, b_l, b_c = _bar_fields(bar)
        price = pos.get("price")
        tp = pos.get("tp_px")
        sl = pos.get("sl_px")
        tp_over = None
        if price and tp:
            tp_over = round(float(tp) / float(price), 4)

        msg = (getattr(ev, "msg", "") or "")
        is_tp = "TP" in msg.upper()
        hit_tp = None
        flags = []
        try:
            if tp and b_h not in ("", None):
                hit_tp = int(float(b_h) >= float(tp) * 0.999)
        except Exception:
            hit_tp = None

        # --- detektor anomali (hanya menandai, tidak mengubah apa pun) ---
        if is_tp and hit_tp == 0:
            flags.append("TP_LABEL_BAR_NO_HIT")     # label TP tapi bar tak menyentuh level
        if is_tp and tp and getattr(ev, "price", None) and abs(float(ev.price) - float(tp)) > 1e-12:
            flags.append("TP_FILL_NE_TP_PX")        # K13b: harga jurnal ≠ harga TP
        if tp_over is not None and abs(tp_over - 1.40) > TP_MULT_TOL:
            flags.append(f"BASIS_WARN(tp/price={tp_over})")   # kelas K96 basis/unit
        if price and b_c not in ("", None):
            try:
                if abs(float(b_c) / float(price) - 1.0) > 0.5:
                    flags.append("BAR_PRICE_FAR_FROM_ENTRY")
            except Exception:
                pass

        # --- L2: harga KEPUTUSAN vs harga FILL (inti audit basis) ---
        fill_px = getattr(ev, "price", None)
        fill_vs_raw = None
        try:
            if ev_price_raw and fill_px:
                fill_vs_raw = round((float(fill_px) / float(ev_price_raw) - 1) * 100, 4)
                if abs(fill_vs_raw) > FILL_TOL * 100:
                    flags.append(f"FILL_NE_TRIGGER({fill_vs_raw:+.2f}%)")
            if ev_price_raw and b_h not in ("", None) and b_l not in ("", None):
                _r = (float(ev_price_raw) / float(b_h) if float(b_h) else 0)
                _rl = (float(ev_price_raw) / float(b_l) if float(b_l) else 0)
                if _r > 1.02 or (0 < _rl < 0.98):
                    flags.append("RAW_OUTSIDE_BAR")  # harga keputusan di luar range bar
        except Exception:
            pass

        _append({
            "ts_wib": _now(), "kind": "EXIT", "token16": getattr(st, "token", "")[:16],
            "sym": getattr(st, "symbol", ""), "regime": getattr(ev, "regime", ""),
            "msg": msg[:120],
            "bar_ts": b_ts, "bar_h": b_h, "bar_l": b_l, "bar_c": b_c,
            "pos_price": _num(price), "tp_px": _num(tp), "sl_px": _num(sl),
            "tp_over_price": tp_over, "bar_hit_tp": "" if hit_tp is None else hit_tp,
            "live_px": _num(live_px), "entry_px_used": _num(entry_px_used),
            "ev_price": _num(getattr(ev, "price", None)),
            "ev_pct": _num(getattr(ev, "outcome_pct", None), 4),
            "ev_usd": _num(getattr(ev, "usd", None), 2),
            "ev_src": ev_src, "ev_price_raw": _num(ev_price_raw),
            "ev_pct_raw": _num(ev_pct_raw, 4), "fill_vs_raw_pct": fill_vs_raw,
            "pool": _pool_of(st), "liq_usd": _num(getattr(st, "liquidity_usd", None), 2),
            "pool_age_h": _age_h(st), "bar_src": getattr(st, "bar_src", "") or "",
            "flag": "|".join(flags),
        })
    except Exception:
        pass


def log_entry(ev, st, pos=None, regime: str = "") -> None:
    """Catat basis entry: pos.price vs tp_px/sl_px (deteksi basis/unit K96)."""
    try:
        price = getattr(pos, "price", None) if pos is not None else None
        tp = getattr(pos, "tp_px", None) if pos is not None else None
        sl = getattr(pos, "sl_px", None) if pos is not None else None
        tp_over = round(float(tp) / float(price), 4) if (price and tp) else None
        flags = []
        if tp_over is not None and abs(tp_over - 1.40) > TP_MULT_TOL:
            flags.append(f"ENTRY_BASIS_WARN(tp/price={tp_over})")
        _append({
            "ts_wib": _now(), "kind": "ENTRY", "token16": getattr(st, "token", "")[:16],
            "sym": getattr(st, "symbol", ""), "regime": regime,
            "msg": (getattr(ev, "msg", "") or "")[:120] if ev is not None else "",
            "pos_price": _num(price), "tp_px": _num(tp), "sl_px": _num(sl),
            "tp_over_price": tp_over,
            "ev_price": _num(getattr(ev, "price", None)) if ev is not None else "",
            "pool": _pool_of(st), "liq_usd": _num(getattr(st, "liquidity_usd", None), 2),
            "pool_age_h": _age_h(st), "bar_src": getattr(st, "bar_src", "") or "",
            "flag": "|".join(flags),
        })
    except Exception:
        pass


def log_state_trace(st, note: str = "close") -> None:
    """Catat saat posisi ditutup + jejak basis yang disimpan (post-mortem)."""
    try:
        sp = getattr(st, "strategy_pos", None) or {}
        price = sp.get("price")
        tp = sp.get("tp_px")
        _append({
            "ts_wib": _now(), "kind": f"CLOSE_{note.upper()}", "token16": getattr(st, "token", "")[:16],
            "sym": getattr(st, "symbol", ""), "regime": str(getattr(st, "strategy_regime", "") or ""),
            "pos_price": _num(price), "tp_px": _num(tp), "sl_px": _num(sp.get("sl_px")),
            "tp_over_price": (round(float(tp) / float(price), 4) if (price and tp) else ""),
            "flag": "STATE_TRACE",
        })
    except Exception:
        pass
