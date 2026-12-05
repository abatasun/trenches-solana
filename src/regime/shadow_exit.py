# -*- coding: utf-8 -*-
"""SHADOW-EXIT (13/10) — bayangan aturan exit alternatif. LOG-ONLY, NOL GATE.

Tujuan: mengukur SECARA FORWARD (bukan hindsight) apakah 3 kandidat aturan exit
akan keluar lebih awal/lebih untung dibanding exit nyata engine:

  1. LQ   : likuiditas ambruk      → liq_now/liq_awal ≤ shadow_exit_lq_thr (0,60)
  2. TR8/TR10/TR12 : trailing lebih rapat (8/10/12%) dari puncak harga live
  3. NOMFE: posisi "mati"          → bars ≥ 2 & MFE < 10%

Kontrak keselamatan (WAJIB dipatuhi):
  * TIDAK mengubah keputusan trading apa pun — hanya menulis baris JSON ke
    logs/regime_shadow_exit.jsonl. Tidak menyentuh state/jurnal/nilai posisi.
  * Fail-open: semua error ditelan (return []) supaya loop trading tak pernah
    terganggu (pola sama dgn shadow_onchain.py).
  * Rollback: config.shadow_exit_enabled=False + restart (1 flag).

Kenapa shadow (bukan langsung pasang): kajian 12/10 (`D:\\bots\\_liqguard_s1.py`,
`_trail2b.py`) gagal membuktikan manfaat secara jujur — metrik liq tercatat SAAT
exit (sebarengan crash), filter mcap tak robust OOS, dan estimasi trailing
ber-hindsight. Satu-satunya cara sah: catat "would-exit" forward, lalu uji OOS
split-waktu setelah 20-30 event. Analisis: tools/shadow_exit_report.py
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_exit.jsonl"

# dedupe: (token16, rule, entry_px) → sudah dilaporkan (1 baris per aturan per posisi)
TRIGGERED: set = set()

DEFAULT_TRAILS = (8.0, 10.0, 12.0)


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def _iso(ts: float) -> str:
    return time.strftime("%d/%m %H:%M:%S", time.localtime(ts))


def _key(token16: str, rule: str, entry_px) -> tuple:
    return (str(token16), str(rule), round(_f(entry_px) or 0.0, 12))


def reset() -> None:
    """Test helper: lupakan dedupe."""
    TRIGGERED.clear()


def observe(cfg, st, token16: str, symbol: str, live_px, entry_px, peak_px=None,
            trail_pct=None, bars=None, ts: float | None = None,
            lane: str | None = None, mcap_entry=None) -> list:
    """Catat baris 'would-exit' bila salah satu aturan kandidat terpicu.

    [K104c] mcap_entry (mcap SAAT ENTRY, dari entry_ctx) → uji band TP tier
    (shadow_tp_tiers): peak menyentuh level TP kelas mcap = kandidat exit dgn
    band sempit/lebar alternatif. LOG-ONLY.

    Return list baris yang ditulis (kosong bila tak ada). Aman: tak pernah raise.
    """
    try:
        if not getattr(cfg, "shadow_exit_enabled", False):
            return []
        live = _f(live_px)
        entry = _f(entry_px)
        if not live or live <= 0 or not entry or entry <= 0:
            return []
        now = float(ts if ts is not None else time.time())
        peak = max(_f(peak_px) or 0.0, live)
        mfe = (peak / entry - 1) * 100.0
        would_pct = (live / entry - 1) * 100.0

        lh = [x for x in (getattr(st, "liq_history", None) or []) if _f(x)]
        liq_ratio = (lh[-1] / lh[0]) if len(lh) >= 4 and lh[0] else None

        hits = []
        thr = float(getattr(cfg, "shadow_exit_lq_thr", 0.60))
        if liq_ratio is not None and liq_ratio <= thr:
            hits.append(("LQ", None, liq_ratio))
        trails = getattr(cfg, "shadow_exit_trails", DEFAULT_TRAILS) or DEFAULT_TRAILS
        tp = _f(trail_pct)
        b = _f(bars)  # [K156] dihitung di awal: guard umur TR di bawah + NOMFE
        _tr_min = _f(getattr(cfg, "shadow_exit_tr_min_bars", 0)) or 0
        _tr_min_on = tuple(_f(x) for x in (getattr(cfg, "shadow_exit_tr_min_bars_trails", ()) or ()))
        for t in trails:
            t = _f(t)
            if not t or t <= 0 or peak <= 0:
                continue
            if live <= peak * (1 - t / 100.0):
                # [K156 07/11] guard umur TR dgn scope per-trail. Replay historis
                # (tools/_replay_k156_guard.py): guard TR*-luas MEMBUANG +$333
                # nilai positif (TR8 bars=0 +$321 & TR12 bars=0 +$36 ikut
                # tersapu) → ditolak; scope final = TR10 saja (bars=0 Σflat
                # −$25, memuat kasus EARLY-RUNNER terburuk −$138 flat / −$69
                # lot $500). bars None tetap dicatat (fail-open, log-only).
                if _tr_min > 0 and t in _tr_min_on and b is not None and b < _tr_min:
                    continue
                hits.append(("TR%g" % t, t / 100.0, liq_ratio))
        nomfe = float(getattr(cfg, "shadow_exit_nomfe_pct", 10.0))
        if b is not None and b >= 2 and mfe < nomfe:
            hits.append(("NOMFE", None, liq_ratio))
        # [K104c] shadow TP-tier per kelas mcap entry (LOG-ONLY): peak >= entry×(1+tp)
        _mt = _f(mcap_entry)
        if _mt and _mt > 0:
            _tiers_m = tuple(getattr(cfg, "sizing_tiers", ()) or ())
            if _tiers_m:
                _tiers_m = sorted(_tiers_m, key=lambda t: float(t[0]))
                _sel = None
                for _t in _tiers_m:
                    if _mt >= float(_t[0]):
                        _sel = _t
                if _sel is None:
                    _sel = _tiers_m[0]
                _tp_tiers = tuple(getattr(cfg, "shadow_tp_tiers", ()) or ())
                _tp = _tp_tiers[min(len(_tp_tiers) - 1, _tiers_m.index(_sel))] if _tp_tiers else None
                if _tp and peak >= entry * (1 + float(_tp) / 100.0):
                    hits.append(("TP%g" % float(_tp), None, liq_ratio))
        if not hits:
            return []

        rows = []
        for rule, tr, lr in hits:
            k = _key(token16, rule, entry)
            if k in TRIGGERED:
                continue
            TRIGGERED.add(k)
            rows.append({
                "ts": round(now, 1),
                "iso": _iso(now),
                "token16": str(token16),
                "symbol": str(symbol or ""),
                "lane": str(lane or "live"),
                "rule": rule,
                "live_px": live,
                "entry_px": entry,
                "peak_px": peak,
                "would_pct": round(would_pct, 3),
                "mfe_pct": round(mfe, 3),
                "liq_ratio": (round(lr, 4) if lr is not None else None),
                "liq_now": (_f(lh[-1]) if lh else None),
                "liq_start": (_f(lh[0]) if lh else None),
                "trail_pct": (round(tr, 4) if tr is not None else None),
                "trail_pct_live": (round(tp, 4) if tp is not None else None),
                "mcap_entry": (round(_mt, 0) if _mt else None),
                "bars": (int(b) if b is not None else None),
            })
        if not rows:
            return []
        with open(PATH, "a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=True) + "\n")
        return rows
    except Exception:
        return []
