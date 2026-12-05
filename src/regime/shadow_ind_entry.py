# -*- coding: utf-8 -*-
"""shadow_ind_entry.py — K139 (04/11): snapshot indikator momentum SAAT ENTRY.
LOG-ONLY, NOL GATE (pola shadow_vr_entry.py K137).

Isi: RSI-14 (Wilder) + price-change 1 bar + price-change 3 bar + vol_ratio,
dihitung MURNI dari st.bars_4h (tanpa API baru). Tujuan: dataset forward utk
menguji threshold kombi ChatGPT (RSI 55-68, PC +1..+5) dgn OOS split-waktu
LOKAL sebelum ada threshold yang dipasang sbg gate/scoring.

Kontrak keselamatan (sama dgn shadow_exit/shadow_vr_entry):
  * TIDAK mengubah keputusan trading — hanya append logs/regime_shadow_ind_entry.jsonl.
  * Fail-open: semua error ditelan (return None).
  * Rollback: config.shadow_ind_entry_enabled=False + restart (1 flag).

Catatan metodologi (studi 04/11, n=38 entry 15/10-04/11 rekonstruksi):
  RSI 55-70 "zona entry" generik TIDAK menunjukkan edge di data kita
  (WR 31% == band lain); di B justru winner RSI med 79 vs loser 53.
  Buy/sell vol ratio BELUM bisa (feed OHLCV total, tanpa split taker) —
  kandidat K140 via DexScreener txns, tetap shadow dulu.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_ind_entry.jsonl"

SEEN: set = set()
SEEN_MAX = 4096


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def rsi14_wilder(closes: list) -> float | None:
    """RSI-14 Wilder dari deret close. None bila <15 close."""
    try:
        if len(closes) < 15:
            return None
        gains, losses = [], []
        for i in range(1, len(closes)):
            ch = closes[i] - closes[i - 1]
            gains.append(max(ch, 0.0))
            losses.append(max(-ch, 0.0))
        ag = sum(gains[:14]) / 14.0
        al = sum(losses[:14]) / 14.0
        for i in range(14, len(gains)):
            ag = (ag * 13 + gains[i]) / 14.0
            al = (al * 13 + losses[i]) / 14.0
        return 100.0 if al == 0 else round(100.0 - 100.0 / (1.0 + ag / al), 1)
    except Exception:
        return None


def observe_buy(cfg, st, token16: str, symbol: str, regime: str,
                ev_price=None, ts: float | None = None,
                absorb_bars=None, retrace_pct=None, lower_high_count=None) -> dict | None:
    """Catat snapshot indikator momentum saat BUY (semua regime). Aman: tak pernah raise.
    [K186 16/11] absorb_bars/retrace_pct/lower_high_count dari objek strategi
    (ugly-reaccumulation @magersih) — log-only, None bila strategi tak punya."""
    try:
        if not getattr(cfg, "shadow_ind_entry_enabled", False):
            return None
        now = float(ts if ts is not None else time.time())
        k = (str(token16), round(now // 3600, 0))
        if k in SEEN:
            return None
        SEEN.add(k)
        if len(SEEN) > SEEN_MAX:
            SEEN.clear()

        bars = getattr(st, "bars_4h", None) or []
        n_bars = len(bars)
        closes = [_f(b[4]) for b in bars if len(b) >= 5 and _f(b[4])]
        rsi = rsi14_wilder(closes) if len(closes) >= 15 else None
        pc1 = round((closes[-1] / closes[-2] - 1) * 100, 2) if len(closes) >= 2 and closes[-2] else None
        pc3 = round((closes[-1] / closes[-4] - 1) * 100, 2) if len(closes) >= 4 and closes[-4] else None
        # vol_ratio: formula sama dgn engine (avg 3 / avg 6) supaya comparable
        vr = None
        if n_bars >= 9:
            vols = [_f(b[5]) for b in bars]
            rec, pri = vols[-3:], vols[-9:-3]
            if all(v is not None for v in rec) and sum(v or 0 for v in pri):
                vr = round((sum(rec) / 3) / (sum(pri) / 6), 2)

        row = {
            "ts": round(now, 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "token16": str(token16),
            "symbol": str(symbol or ""),
            "regime": str(regime or ""),
            "rsi14": rsi,
            "pc1_pct": pc1,
            "pc3_pct": pc3,
            "vol_ratio": vr,
            "n_bars": n_bars,
            "entry_px": _f(ev_price),
            # [K186] konteks reaccumulation dari strategi (None = lane tanpa fitur)
            "absorb_bars": _f(absorb_bars),
            "retrace_pct": _f(retrace_pct),
            "lower_high_count": _f(lower_high_count),
        }
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=True) + "\n")
        return row
    except Exception:
        return None


def reset() -> None:
    """Test helper: lupakan dedupe."""
    SEEN.clear()
