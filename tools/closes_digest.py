# -*- coding: utf-8 -*-
"""Digest "close terakhir" dari logs/regime_journal.csv — DETERMINISTIK.

Alasan dibuat (06/10): digest manual/LLM memakai kolom durasi campur satuan
(`j` & `h`) dan TIDAK sinkron dgn lama tahan jurnal:
  0x385f4f tertulis 6.6j  vs aktual 1,9 menit
  0x9dba0d tertulis 0.3j  vs aktual 8,48 jam
  0x238e40 tertulis 4.1h  vs aktual 3,4 jam
Script ini satu-satunya sumber: durasi = ts(SELL) − ts(BUY terakhir token yg
sama), SATU satuan (<90 menit → 'Xm'; ≥90 menit → 'X.Xj' = jam).

Flag ⚠ K96: harga entry tidak 1 skala dgn harga token independen (cache GMGN)
→ PnL baris itu tidak valid (kasus 0x385f4f -99,37% palsu).
Flag ⚠ USD: |usd − capital×pct/100| > $1 (basis lot bukan $1000).
Flag 🔖: baris write-off orphan lot (bukan exit pasar).
Flag ⚠️KOREKSI (09/10): baris ada di sidecar `logs/regime_journal_corrections.csv`
→ `usd_real` OTORITATIF (sama dgn bot TG). Heuristik K96 dipakai HANYA untuk
baris yang tidak ada di sidecar (jangan hitung dua kali).

Usage:
  python tools/closes_digest.py                 # 15 close terakhir
  python tools/closes_digest.py -n 30
  python tools/closes_digest.py --scan          # audit SEMUA close (cari K96)
  python tools/closes_digest.py --json out.json
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
JOURNAL = ROOT / "logs" / "regime_journal.csv"
# 09/10: koreksi otoritatif (sumber sama dgn bot TG D:/regime-tg-bot/tg_bot.py)
CORRECTIONS = ROOT / "logs" / "regime_journal_corrections.csv"
CAPITAL = 1000.0        # basis nominal jurnal (usd = capital × outcome_pct/100)
K96_LO, K96_HI = 0.25, 4.0
MAX_PX_AGE_H = 6.0      # TTL info GMGN — hanya harga cache sezaman yg sah dipakai


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _hm(ts) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%d/%m %H:%M")
    except Exception:
        return "?"


def fmt_hold(sec: float | None) -> str:
    """SATU satuan: menit kalau <90m, jam (1 desimal) selebihnya."""
    if sec is None or sec < 0:
        return "?"
    m = sec / 60.0
    return f"{m:.0f}m" if m < 90 else f"{sec/3600.0:.1f}j"


def token_px_ref(token_full: str):
    """Harga token independen (cache GMGN info). (px, ts) | (None, 0).

    Jurnal hanya menyimpan 16 hex pertama → resolve dulu ke alamat penuh lewat
    indeks key cache GMGN (`info|robinhood:0x…`)."""
    try:
        from trenches.gmgn_enrich import token_price_cached
        full = _addr_index().get((token_full or "").lower(), token_full)
        return token_price_cached(full)
    except Exception:
        return None, 0.0


_ADDR_IDX: dict | None = None


def _addr_index() -> dict:
    """prefix16 (lowercase) → alamat 64-hex, dari key cache GMGN info."""
    global _ADDR_IDX
    if _ADDR_IDX is None:
        _ADDR_IDX = {}
        try:
            from trenches.gmgn_enrich import _cache_all
            for k in (_cache_all() or {}):
                if k.startswith("info|"):
                    full = k.split(":", 1)[-1]
                    if len(full) >= 16:
                        _ADDR_IDX[full[:16].lower()] = full
        except Exception:
            pass
    return _ADDR_IDX


def load(path: Path = JOURNAL):
    return list(csv.DictReader(io.open(path, encoding="utf-8-sig")))


# ── sidecar koreksi (09/10) ────────────────────────────────────────────────

def _ckey(token: str, ts) -> tuple:
    """Kunci baris: (token16 lowercase, ts sebagai str int)."""
    t = (token or "").strip().lower()
    try:
        return (t, str(int(float(ts))))
    except (TypeError, ValueError):
        return (t, "")


_CORR_CACHE: dict = {"path": None, "mtime": None, "map": {}}


def load_corrections(path: Path | None = None) -> dict:
    """{ (token16, ts_str): {usd_as_written, usd_real, reason, symbol} }.

    mtime-cache; file tak ada / rusak → {} (digest tetap jalan, tanpa koreksi)."""
    p = Path(path or CORRECTIONS)
    try:
        mt = p.stat().st_mtime
    except OSError:
        _CORR_CACHE.update(path=str(p), mtime=None, map={})
        return {}
    if _CORR_CACHE["path"] == str(p) and _CORR_CACHE["mtime"] == mt:
        return _CORR_CACHE["map"]
    out: dict = {}
    try:
        with p.open(encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                k = _ckey(r.get("token"), r.get("ts"))
                out[k] = {
                    "usd_as_written": _f(r.get("usd_as_written")),
                    "usd_real": _f(r.get("usd_real")),
                    "reason": (r.get("reason") or "").strip(),
                    "symbol": (r.get("symbol") or "").strip(),
                }
    except Exception:
        out = {}
    _CORR_CACHE.update(path=str(p), mtime=mt, map=out)
    return out


def apply_corrections(closes, corr: dict):
    """Set usd_real/usd_as_written/corr_reason untuk baris yang ada di sidecar."""
    for c in closes:
        hit = corr.get(_ckey(c["token16"], c["exit_ts"]))
        if not hit or hit.get("usd_real") is None:
            continue
        c["usd_real"] = hit["usd_real"]
        c["usd_as_written"] = hit["usd_as_written"] if hit["usd_as_written"] is not None else c["usd"]
        c["corr_reason"] = hit["reason"]
        # pct efektif = usd_real / CAPITAL × 100 (konsisten dgn basis nominal jurnal)
        c["pct_real"] = (hit["usd_real"] / CAPITAL * 100.0)
    return closes


def pair_closes(rows):
    """Pasangkan SELL dgn BUY terakhir token yg sama → list dict close."""
    open_pos: dict = {}
    closes = []
    for r in rows:
        tok = r.get("token") or ""
        kind = (r.get("event_kind") or "").strip()
        if kind == "BUY":
            open_pos[tok] = {"ts": _f(r.get("ts")), "price": _f(r.get("price")),
                             "regime": r.get("regime")}
        elif kind == "SELL":
            o = open_pos.get(tok) or {}
            entry_ts, entry_px = o.get("ts"), o.get("price")
            exit_ts = _f(r.get("ts"))
            hold = (exit_ts - entry_ts) if (entry_ts and exit_ts) else None
            closes.append({
                "token16": tok, "symbol": r.get("symbol") or tok,
                "lane_exit": r.get("regime") or "",
                "lane_entry": o.get("regime") or "",
                "entry_ts": entry_ts, "exit_ts": exit_ts, "hold_s": hold,
                "entry_px": entry_px, "exit_px": _f(r.get("price")),
                "pct": _f(r.get("outcome_pct")), "usd": _f(r.get("usd")),
                "msg": (r.get("msg") or "").strip(),
                "mcap": _f(r.get("mcap_usd")),
            })
    return closes


def annotate(c: dict) -> dict:
    """Tambah flag: k96 (px_ratio), usd_basis, write_off, + koreksi K96.

    PENTING: harga pembanding GMGN hanya sah kalau cache-nya SEZAMAN dgn entry
    (TTL info 6j). Kalau cache lebih tua (token sudah pump/crash sejak itu),
    rasio harga bukan bukti satuan → tandai 'stale', JANGAN diflag K96.
    """
    px, px_ts = token_px_ref(c["token16"]) if c["token16"] else (None, 0.0)
    c["px_ref"] = px
    c["px_age_h"] = ((c["entry_ts"] - px_ts) / 3600.0
                     if (px_ts and c["entry_ts"]) else None)
    fresh = bool(c["px_age_h"] is not None and abs(c["px_age_h"]) <= MAX_PX_AGE_H)
    c["px_fresh"] = fresh
    c["px_ratio"] = ((c["entry_px"] / px) if (px and c["entry_px"]) else None)
    c["k96"] = bool(fresh and c["px_ratio"]
                    and (c["px_ratio"] > K96_HI or c["px_ratio"] < K96_LO))
    # koreksi: exit_px valid (satuan token) → pnl dihitung dari harga token
    c["corr_pct"] = c["corr_usd"] = None
    if c["k96"] and c["exit_px"] and px:
        c["corr_pct"] = (c["exit_px"] / px - 1) * 100.0
        c["corr_usd"] = CAPITAL * c["corr_pct"] / 100.0
    exp = CAPITAL * (c["pct"] or 0) / 100.0
    c["usd_basis"] = bool(c["usd"] is not None and abs(c["usd"] - exp) > 1.0)
    up = c["msg"].upper()
    c["write_off"] = ("WRITE-OFF" in up) or ("ORPHAN" in up)
    # default (tanpa sidecar)
    c.setdefault("usd_real", None)
    c.setdefault("usd_as_written", None)
    c.setdefault("corr_reason", None)
    c.setdefault("pct_real", None)
    return c


def is_corrected(c: dict) -> bool:
    return c.get("usd_real") is not None


def eff_pct(c: dict):
    """Pct efektif: sidecar > as-written."""
    return c["pct_real"] if is_corrected(c) else c["pct"]


def eff_usd(c: dict) -> float:
    """USD efektif (angka jujur per baris)."""
    if is_corrected(c):
        return c["usd_real"] or 0.0
    if c["write_off"]:
        return 0.0
    if c["k96"]:
        return c["corr_usd"] or 0.0
    return c["usd"] or 0.0


def lane_tag(c: dict) -> str:
    le, lx = c["lane_entry"], c["lane_exit"]
    if le and lx and le != lx:
        return f"{le}→{lx}"
    return lx or le or "?"


def render(closes, n=None):
    out = []
    for c in closes:
        p = eff_pct(c)
        if is_corrected(c):
            emoji = "⚪"
        else:
            emoji = "🟢" if (p or 0) >= 0 else "🔴"
        flags = ""
        if is_corrected(c):
            wr = c["usd_as_written"]
            wr_s = f"${wr:+,.0f}" if wr is not None else "?"
            flags += (f" ⚠️KOREKSI(as-written {wr_s} → ${c['usd_real']:+,.0f}"
                      + (f"; {c['corr_reason'][:38]}" if c["corr_reason"] else "") + ")")
        if c["k96"] and not is_corrected(c):
            flags += (f" ⚠K96(entry {c['px_ratio']:.4g}× dari $ {c['px_ref']:.6g}"
                      f" → pnl jujur {c['corr_pct']:+.1f}%)" if c["corr_pct"] is not None
                      else f" ⚠K96(entry {c['px_ratio']:.4g}× dari $ {c['px_ref']:.6g})")
        if c["usd_basis"] and not is_corrected(c):
            flags += " ⚠USD(basis lot≠$1000)"
        if c["write_off"]:
            flags += " 🔖write-off"
        out.append(
            f"{emoji} {c['token16']} [{lane_tag(c)}] {fmt_hold(c['hold_s'])} "
            f"{p:+.1f}% (${(eff_usd(c)):+,.0f}) | {c['msg']}{flags}"
            f"   · {_hm(c['entry_ts'])}→{_hm(c['exit_ts'])}"
        )
    return out


def totals(closes):
    gross = sum((c["usd"] or 0) for c in closes)                      # as-written
    wo = sum((c["usd"] or 0) for c in closes if c["write_off"])
    fake = sum((c["usd"] or 0) for c in closes if c["k96"] and not is_corrected(c))
    k96_corr = sum((c["corr_usd"] or 0) for c in closes
                   if c["k96"] and not is_corrected(c))
    corr = [c for c in closes if is_corrected(c)]
    corr_written = sum((c["usd_as_written"] or 0) for c in corr)
    corr_real = sum((c["usd_real"] or 0) for c in corr)
    live = [c for c in closes
            if not c["write_off"] and not c["k96"] and not is_corrected(c)]
    w = sum(1 for c in live if (c["pct"] or 0) > 0)
    return {"n": len(closes), "gross": gross, "write_off": wo, "k96_fake": fake,
            "k96_corr": k96_corr, "corr_n": len(corr),
            "corr_written": corr_written, "corr_real": corr_real,
            "excl": sum(eff_usd(c) for c in closes),
            "n_live": len(live), "wins_live": w}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-n", type=int, default=15)
    ap.add_argument("--scan", action="store_true",
                    help="audit SEMUA close (cari indikasi K96 / basis USD)")
    ap.add_argument("--json", default=None, help="tulis hasil ke file JSON")
    ap.add_argument("--source", default=str(JOURNAL))
    ap.add_argument("--corrections", default=str(CORRECTIONS),
                    help="sidecar koreksi (default logs/regime_journal_corrections.csv)")
    ap.add_argument("--max-age-h", type=float, default=MAX_PX_AGE_H,
                    help="umur maks cache GMGN agar rasio sah sbg bukti satuan (jam)")

    a = ap.parse_args()
    globals()["MAX_PX_AGE_H"] = a.max_age_h

    rows = load(Path(a.source))
    corr = load_corrections(Path(a.corrections))
    closes = apply_corrections([annotate(c) for c in pair_closes(rows)], corr)

    if a.scan:
        tested = [c for c in closes if c["px_fresh"]]
        bad = [c for c in tested if c["k96"] or c["usd_basis"]]
        print(f"# SCAN {len(closes)} close · bisa diuji {len(tested)} "
              f"(cache GMGN sezaman ≤{a.max_age_h:g}j) · {len(bad)} anomali")
        print(f"#   K96 px {sum(1 for c in tested if c['k96'])} · "
              f"basis USD {sum(1 for c in tested if c['usd_basis'])} · "
              f"sidecar {sum(1 for c in closes if is_corrected(c))}")
        for c in bad:
            print(render([c])[0])
        return

    sel = closes[-a.n:][::-1]          # close terbaru dulu
    print(f"# {len(sel)} close terakhir · sumber {a.source}")
    print(f"# digenerate {datetime.now():%d/%m %H:%M} · durasi = ts(SELL)−ts(BUY), satu satuan")
    for line in render(sel):
        print(line)
    t = totals(sel)
    print(f"# total dilaporkan (as-written) : ${t['gross']:+,.2f}  (n={t['n']})")
    if t["write_off"]:
        print(f"# − write-off orphan lot  : ${-t['write_off']:+,.2f}"
              f"  (bukan exit pasar, keputusan akun)")
    if t["k96_fake"]:
        print(f"# − baris K96 (px palsu)  : ${-t['k96_fake']:+,.2f}"
              f"  → dikoreksi ${t['k96_corr']:+,.2f} (harga token, bukan quote pool)")
    if t["corr_n"]:
        print(f"# − koreksi sidecar ({t['corr_n']} baris) : as-written "
              f"${t['corr_written']:+,.2f} → jujur ${t['corr_real']:+,.2f}")
    print(f"# = angka jujur           : ${t['excl']:+,.2f} "
          f"(n_live={t['n_live']}, menang {t['wins_live']})")
    if a.json:
        Path(a.json).write_text(json.dumps({"closes": sel, "totals": t}, indent=1),
                                encoding="utf-8")
        print(f"# json → {a.json}")


if __name__ == "__main__":
    main()
