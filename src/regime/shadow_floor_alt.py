# -*- coding: utf-8 -*-
"""SHADOW-FLOOR-ALT (K147, 06/11) — bayangan kandidat yang K122 blokir tapi
lolos setup alternatif operator: mcap>=100k & LIQ>=50k (asli, bukan aproksimasi).

Latar (sesi 06/11, hipotesis operator "liquidity sebagai patokan, bukan mcap"):
  * Historis pra-floor (liq diaproksimasi K33-terbalik dari ec): mcap<500k &
    liq>=50k → PF 1,90 +$6.489 (n=71); mc 100-500k & liq>=50k +vr+fomo →
    PF 1,59 +$2.449. TAPI sejak floor 500k live (25/10), jurnal NOL trade di
    band itu → OOS alternatif tidak bisa dibuktikan dari data riil (sensor
    data oleh floor itu sendiri).
  * Jalur sah = FORWARD: tiap kandidat BUY yang K122 blokir (mcap<500k) tetap
    dicatat bila lolos setup alternatif; price-path 48j dilacak di sini
    (verdict WIN/DEAD/FLAT ala radar 001) — tidak perlu join jurnal karena
    kandidat tidak pernah dieksekusi.

Kontrak keselamatan (sama dgn shadow_bvr_blocked.py K144):
  * LOG-ONLY, NOL GATE — TIDAK mengubah keputusan trading; hanya append JSONL
    ke logs/regime_shadow_floor_alt.jsonl. Tidak menyentuh state/jurnal/posisi.
  * Fail-open: semua error ditelan (return None) — loop trading tak terganggu.
  * Liq asli dibaca dari st.liquidity_usd (diisi pipeline on-chain shadow C3 /
    fetcher), BUKAN aproksimasi ec.
  * Rollback: cfg.shadow_floor_alt_enabled=False + restart (1 flag).

Baris JSONL:
  event=BLOCKED_ALT (kandidat lolos setup alt): ts, iso, token16, symbol,
    regime, mcap_usd, liquidity_usd, vr, holders_delta, entry_px, n_bars.
  event=VERDICT: token16, verdict WIN/DEAD/FLAT, peak_pct, end_pct (48j).
Vonis: WIN jika peak >= +50% dari px blok; DEAD jika end <= -30%; else FLAT
(konsisten dgn radar 001: WIN_PCT 50, DEAD_PCT -30).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_floor_alt.jsonl"

MCAP_MIN = 100_000.0     # setup operator: mcap >= 100k
LIQ_MIN = 50_000.0       # garis data 06/11: liq >= 50k (bukan 20k - lihat analisa)
TRACK_S = 48 * 3600      # lacak 48 jam
WIN_PCT = 50.0
DEAD_PCT = -30.0

# [K188d 27/11] Band per-network — di-PRE-REGISTER sebelum data Solana dilihat.
# Alasan: pool Solana (graduan pump) hidup di mcap 20-300k / liq 5-40k, jadi band
# RH (mc>=100k & liq>=50k) praktis tak pernah kena → instrumen forward buta.
# RH TIDAK berubah sedikit pun (band robinhood = nilai lama).
FLOOR_USD = 500_000.0
BANDS = {
    "robinhood": {"mcap_min": MCAP_MIN, "liq_min": LIQ_MIN},
    "solana": {"mcap_min": 20_000.0, "liq_min": 10_000.0},
}

# state in-memory: token16 -> dict(px, ts, peak_px, peak_ts, last_px, mcap, liq, verdict)
TRACK: dict = {}
TRACK_MAX = 512


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def _append(row: dict) -> None:
    with PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _verdict(tk: dict, now: float) -> str | None:
    px0 = tk["px"]
    if not px0 or px0 <= 0:
        return "SKIP"
    peak_pct = (tk["peak_px"] / px0 - 1.0) * 100.0
    end_pct = (tk["last_px"] / px0 - 1.0) * 100.0
    if peak_pct >= WIN_PCT:
        return "WIN"
    if end_pct <= DEAD_PCT:
        return "DEAD"
    if now - tk["ts"] >= TRACK_S:
        return "FLAT"
    return None


def observe_blocked_alt(cfg, st, token16: str, symbol: str, regime: str,
                        vr, holders_delta, msg: str = "",
                        ev_price=None, ts: float | None = None) -> dict | None:
    """Catat kandidat yang K122 blokir TAPI lolos setup alt (mc>=100k & liq>=50k).

    Dipanggil HANYA bila ev NOTE berasal dari floor gate (mcap<floor). Aman:
    tak pernah raise. Return row bila tercatat (utk test), None selainnya.
    """
    try:
        if not getattr(cfg, "shadow_floor_alt_enabled", False):
            return None
        now = float(ts if ts is not None else time.time())

        # 1) update pelacakan harga kandidat lama (price-path 48j)
        _tick_prices(st, token16, now)

        # 2) kandidat baru: mcap harus DI BAWAH floor utk relevan (kalau >=floor
        #    berarti bukan kasus floor), dan lolos setup alt
        mcap = _f(getattr(st, "mcap_usd", None))
        liq = _f(getattr(st, "liquidity_usd", None))
        px = _f(ev_price) or 0.0
        net = str(getattr(cfg, "network", "robinhood") or "robinhood")
        band = BANDS.get(net) or BANDS["robinhood"]
        if mcap is None or mcap >= FLOOR_USD:
            return None
        if mcap < band["mcap_min"] or liq is None or liq < band["liq_min"]:
            return None
        if px <= 0:
            return None
        if token16 in TRACK:
            return None  # sudah dilacak

        row = {
            "event": "BLOCKED_ALT", "ts": round(now, 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "token16": str(token16), "symbol": str(symbol or ""),
            "regime": str(regime or ""), "mcap_usd": mcap, "liquidity_usd": liq,
            "vr": _f(vr), "holders_delta": _f(holders_delta),
            "entry_px": px, "msg": str(msg or "")[:90],
            "n_bars": len(getattr(st, "bars_4h", None) or []),
            "network": net, "band_mcap_min": band["mcap_min"],
            "band_liq_min": band["liq_min"],
        }
        _append(row)
        TRACK[token16] = {"px": px, "ts": now, "peak_px": px, "peak_ts": now,
                          "last_px": px, "mcap": mcap, "liq": liq, "verdict": None}
        if len(TRACK) > TRACK_MAX:
            TRACK.clear()
        return row
    except Exception:
        return None


def _tick_prices(st, token16: str, now: float) -> None:
    """Update price-path kandidat terlacak dari st (px live saat cycle berjalan).

    Sumber px: st.last_px (diisi loop utama utk token tracked) / bars_4h terakhir.
    Vonis sekali per token (konsisten radar 001).
    """
    try:
        tk = TRACK.get(str(token16))
        if tk is None or tk.get("verdict"):
            return
        px = None
        lp = _f(getattr(st, "last_px", None))
        if lp:
            px = lp
        else:
            bars = getattr(st, "bars_4h", None) or []
            if bars:
                # [K178-fix 15/11] kolom close = indeks 4 (format bar [ts,o,h,l,c,vol]).
                # Sebelumnya [5] = VOLUME → peak verdict jadi vol/px (kasus 0xedb515
                # WIN +18,1 miliar % = vol $178 ÷ entry 0,00098 — mustahil).
                px = _f(bars[-1][4])  # close bar terakhir
        if not px:
            return
        if px > tk["peak_px"]:
            tk["peak_px"] = px
            tk["peak_ts"] = now
        tk["last_px"] = px
        v = _verdict(tk, now)
        if v:
            tk["verdict"] = v
            px0 = tk["px"]
            _append({
                "event": "VERDICT", "ts": round(now, 1),
                "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
                "token16": str(token16), "verdict": v,
                "peak_pct": round((tk["peak_px"] / px0 - 1.0) * 100.0, 1),
                "end_pct": round((tk["last_px"] / px0 - 1.0) * 100.0, 1),
                "mcap_usd": tk["mcap"], "liquidity_usd": tk["liq"],
            })
    except Exception:
        return


def report() -> dict:
    """Ringkasan kohort terlacak (utk alat laporan/manual)."""
    out = {"tracked": len(TRACK), "verdicts": {}}
    for tk in TRACK.values():
        v = tk.get("verdict") or "PENDING"
        out["verdicts"][v] = out["verdicts"].get(v, 0) + 1
    return out
