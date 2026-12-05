# -*- coding: utf-8 -*-
"""SHADOW-VR-ENTRY C_POSTPUMP (K137, 04/11) — bayangan gate volume-ratio utk
entry lane C. LOG-ONLY, NOL GATE (pola shadow_exit.py 13/10 & K134).

Latar (bedah 04/11, tools/_probe_cvr_0411.py):
  * Lane C dua kali gagal dgn vr: K90 27/09 (vr>=0.3 PF 0,62 < baseline 0,73)
    dan K110 24/10 (gate kualitas C off: on/off netral). Namun kedua uji pakai
    kolom vr era campur (pra-K99 = vol EXIT). Belum pernah ada pengukuran
    FORWARD vr SAAT ENTRY khusus C.
  * Coverage entry_ctx vr C post-K99 cuma 24% (6/25) — fail-closed ala K136
    akan memblokir 76% entry C (net realisasi -$1.655 ikut terbuang).
  * Hipotesis terbuka: di C (post-pump absorb→reclaim), vr RENDAH = absorb
    sehat (kebalikan D). Satu-satunya cara sah: catat vr tiap BUY C forward,
    lalu OOS split-waktu setelah n>=20 close ber-vr.

Kontrak keselamatan (sama dgn shadow_exit.py):
  * TIDAK mengubah keputusan trading apa pun — hanya append baris JSON ke
    logs/regime_shadow_vr_entry.jsonl. Tidak menyentuh state/jurnal/posisi.
  * Fail-open: semua error ditelan (return None) — loop trading tak terganggu.
  * Rollback: config.shadow_vr_entry_enabled=False + restart (1 flag).

Baris yang ditulis (saat BUY C):
  ts, iso, token16, symbol, vr (None bila bars_4h<9), n_bars (jumlah bar 4h),
  mcap_usd, holders_delta, entry_px — pengait outcome dilakukan terpisah dari
  jurnal (join token16+ts BUY↔SELL) oleh tools/shadow_vr_report.py.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_vr_entry.jsonl"

# dedupe: 1 baris per (token16, ts-buy) — BUY C bisa muncul ulang di cycle berikut
SEEN: set = set()
SEEN_MAX = 4096  # batas memori; cukup utk hari-hari operasi


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def observe_buy(cfg, st, token16: str, symbol: str, ev_price=None,
                holders_delta=None, ts: float | None = None) -> dict | None:
    """Catat snapshot vr SAAT ENTRY untuk BUY C_POSTPUMP. Aman: tak pernah raise."""
    try:
        if not getattr(cfg, "shadow_vr_entry_enabled", False):
            return None
        now = float(ts if ts is not None else time.time())
        k = (str(token16), round(now // 3600, 0))  # dedupe per jam per token
        if k in SEEN:
            return None
        SEEN.add(k)
        if len(SEEN) > SEEN_MAX:
            SEEN.clear()

        bars = getattr(st, "bars_4h", None) or []
        n_bars = len(bars)
        vr = None
        if n_bars >= 9:
            rec = [_f(b[5]) for b in bars[-3:]]
            pri = [_f(b[5]) for b in bars[-9:-3]]
            if all(rec) and any(pri) and sum(pri):
                vr = round(sum(rec) / len(rec) / (sum(pri) / len(pri)), 2)

        row = {
            "ts": round(now, 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "token16": str(token16),
            "symbol": str(symbol or ""),
            "vr": vr,                      # None = data volume belum cukup (fail-honest)
            "n_bars": n_bars,
            "mcap_usd": (_f(getattr(st, "mcap_usd", None))),
            "holders_delta": (_f(holders_delta) if holders_delta is not None else None),
            "entry_px": _f(ev_price),
        }
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=True) + "\n")
        return row
    except Exception:
        return None


def reset() -> None:
    """Test helper: lupakan dedupe."""
    SEEN.clear()
