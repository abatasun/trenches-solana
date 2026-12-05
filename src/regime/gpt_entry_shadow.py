# -*- coding: utf-8 -*-
"""gpt_entry_shadow.py — K218 (01/12): bayangan ENTRY ala share ChatGPT
6b0e06ac (deteksi Accumulation → Buyer Dominance → Breakout Confirm, Dual
Engine A=5 / B=8 indikator). Sisi EXIT share (ladder 10/18/30 + SL adaptif)
SENGAJA TIDAK diuji: K211 TOLAK ladder, K214 shadow Σ -18,8pp vs live. Yang
diuji entry-only → adu bersih vs hasil live di token yang sama.

RUANG LINGKUP (prereg docs/preregister_k218_gpt_entry_0112.md):
  * Log-only, NOL efek keputusan. Posisi nyata tetap milik engine.
  * Kedua engine independen (A/B), satu feed, tidak saling meminjam sinyal.

SINYAL (threshold = angka SHARE, dibekukan di prereg; None → komponen 0 +
kolom coverage, jujur kosong):
  * VR mikro & bs: jsonl K215 (event "vr" terakhir per token, TTL 10 menit).
  * Holder growth / liq / ATR / breakout: dari st (bars_4h, liq_usd, ctx).
  * Whale & smart money: cache K212 (whale_top10._CACHE) bila ada.

KONTRAK jsonl (logs/regime_gpt_entry.jsonl):
  * event "stage"     : transisi fase per token per engine (dedupe).
  * event "would_buy" : engine=a/b, px, stage_alloc 30/70 ($15/$35 dari $50),
    skor, coverage, matched (engine entry di cycle sama).
  * event "pair"      : would-buy 24-72j dipasangkan harga live sekarang →
    fwd_ret NET 0,9% (pola K208), plus outcome live bila ada.

Fail-open: tak pernah raise. Rollback: gpt_entry_shadow_enabled=False +
restart (1 flag). NOL efek ke executor/jurnal trade engine.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_gpt_entry.jsonl"
STATE_PATH = ROOT / "logs" / "gpt_entry_state.json"

# --- angka share (prereg, jangan di-tune) ------------------------------------
VR_MIN = 1.5          # buyer dominance stage
BS_STAGE = 1.3        # bs_1m >= 1.3
BS_BLOCK = 0.65       # di bawah ini = distribusi, blok
HOLD_MIN = 0.0        # holders_delta > 0
LIQ_MIN_USD = 20_000.0
ATR_MIN_PCT, ATR_MAX_PCT = 1.0, 15.0     # 1% <= atr/close <= 15%
BREAK_CHASE_MAX = 1.05                   # live <= breakout*1.05 (anti-chase)
STAGE_B_TTL_BARS = 8                     # stage B berlaku <= 8 bar 4h
SCORE_ENTRY = 70.0
SCORE_FULL = 80.0
COST_PCT = 0.9                           # net = bruto - cost satu sisi
PAIR_MIN_AGE_S = 24 * 3600.0
PAIR_MAX_AGE_S = 72 * 3600.0
VR_TTL_S = 600.0                         # jsonl K215 lebih tua = None
REF_USD = 50.0                           # referensi sizing shadow
ALLOC = (0.30, 0.70)                     # starter 30% / add-on 70%

W_A = {"volume": 20.0, "holder": 15.0, "bs": 25.0, "whale": 25.0, "exh": 15.0}
W_B = {"volume": 15.0, "holder": 10.0, "bs": 20.0, "whale": 15.0, "exh": 10.0,
       "atr": 10.0, "liq": 10.0, "sm": 10.0}

# VR mikro terakhir per token16: {"ts","vr","bs","sell_1m","sell_20m"}
_VR: dict = {}
# fase per (engine, token16): {"stage","ts","px","stage_b_bar"}
_STATE: dict = {}
# would-buy belum dipasangkan: token16 -> [{"ts","px","engine"}]
_OPEN: dict = {}
_LOADED = False


def _f(x):
    try:
        v = float(x)
        return v if v == v else None
    except Exception:
        return None


def reset() -> None:
    """Reset state in-memory (dipakai test)."""
    global _LOADED
    _VR.clear()
    _STATE.clear()
    _OPEN.clear()
    _LOADED = False


def _load_state() -> None:
    global _LOADED
    if _LOADED:
        return
    _LOADED = True
    try:
        d = json.loads(STATE_PATH.read_text())
        for k, v in (d.get("state") or {}).items():
            _STATE[k] = v
        for k, v in (d.get("open") or {}).items():
            _OPEN[k] = v
    except Exception:
        pass


def _save_state() -> None:
    try:
        STATE_PATH.write_text(json.dumps({
            "state": _STATE, "open": _OPEN,
        }, separators=(",", ":")))
    except Exception:
        pass


def _write(row: dict) -> None:
    try:
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, separators=(",", ":")) + "\n")
    except Exception:
        pass


def _tg_send(text: str) -> None:
    """[K218 alert 01/12] Ghost alert Telegram utk would-buy & pair.
    Pemberitahuan SAJA — tetap log-only, tidak mengubah gate/keputusan.
    Cred dari env → fallback .env fleet (pola engine._tg_send)."""
    try:
        import os
        import urllib.parse
        import urllib.request
        token = os.environ.get("TELEGRAM_BOT_TOKEN")
        chat = os.environ.get("TELEGRAM_CHAT_ID")
        for env_path in (ROOT.parent / "eth-usdc-base-bot" / ".env", ROOT / ".env"):
            if (not token or not chat) and env_path.exists():
                for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("TELEGRAM_BOT_TOKEN="):
                        token = line.split("=", 1)[1].strip()
                    elif line.startswith("TELEGRAM_CHAT_ID="):
                        chat = line.split("=", 1)[1].strip()
        if not token or not chat:
            return
        data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
        urllib.request.urlopen(urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage", data=data), timeout=10)
    except Exception:
        pass  # alert gagal tidak boleh matikan lane shadow


def ingest_vr(row: dict) -> None:
    """Panggil dari wiring saat jsonl K215 menghasilkan event 'vr' (atau
    dibaca dari file oleh observe). Simpan snapshot VR mikro terakhir."""
    t = str(row.get("token16") or "")
    if not t:
        return
    _VR[t] = {
        "ts": _f(row.get("ts")) or time.time(),
        "vr": _f(row.get("vr_1m_20m")),
        "bs": _f(row.get("bs_1m")),
        "sell_1m": _f(row.get("vsell_1m")),
        "sell_20m": _f(row.get("vol_20m")),
    }


def _vr_snapshot(token16: str, now: float) -> dict | None:
    # 1) Sumber utama: cache in-memory K215 (data row jsonl, TTL-nya 70s)
    try:
        from .vol_windows import _CACHE as _VC  # read-only
        rec = _VC.get(token16) or {}
        d = rec.get("data")
        if d and (now - float(rec.get("ts") or 0)) <= max(VR_TTL_S, 70.0):
            return {"ts": float(rec.get("ts") or 0),
                    "vr": _f(d.get("vr_1m_20m")), "bs": _f(d.get("bs_1m")),
                    "sell_1m": _f(d.get("vsell_1m")),
                    "sell_20m": _f(d.get("vol_20m"))}
    except Exception:
        pass
    # 2) Fallback: ingest jsonl (boot seed / test)
    snap = _VR.get(token16)
    if not snap:
        return None
    if now - float(snap.get("ts") or 0) > VR_TTL_S:
        return None
    return snap


def _atr14(bars: list) -> float | None:
    """ATR-14 (Wilder) dari bars [ts,o,h,l,c,v]."""
    try:
        if len(bars) < 15:
            return None
        trs = []
        for i in range(1, len(bars)):
            h, l, pc = bars[i][2], bars[i][3], bars[i - 1][4]
            trs.append(max(h - l, abs(h - pc), abs(l - pc)))
        atr = sum(trs[:14]) / 14.0
        for tr in trs[14:]:
            atr = (atr * 13 + tr) / 14.0
        return atr
    except Exception:
        return None


def _whale_flags(token16: str) -> dict:
    """Baca cache K212 (jika modul tereload): whale_exit / accumulation."""
    try:
        from .whale_top10 import _CACHE  # noqa: read-only
        rec = _CACHE.get(token16) or {}
        delta = _f(rec.get("delta"))
        return {"whale_exit": bool(delta is not None and delta <= -5.0),
                "whale_accum": bool(delta is not None and delta >= 5.0),
                "whale_cov": delta is not None}
    except Exception:
        return {"whale_exit": False, "whale_accum": False, "whale_cov": False}


def _score(engine: str, f: dict) -> tuple[float, float]:
    """Skor 0-100 + coverage (fraksi komponen terisi). None → 0."""
    comps_a = {
        "volume": f.get("vr"), "holder": f.get("holder"), "bs": f.get("bs"),
        "whale": 1.0 if f.get("whale_accum") else 0.0, "exh": f.get("exh"),
    }
    if engine == "a":
        w = W_A
        cov = sum(1 for v in comps_a.values() if v is not None) / len(comps_a)
        return sum(_s(v) * w[k] for k, v in comps_a.items()), cov
    comps_b = dict(comps_a)
    comps_b["atr"] = f.get("atr_ok")
    comps_b["liq"] = f.get("liq_ok")
    comps_b["sm"] = 1.0 if f.get("whale_accum") else 0.0
    w = W_B
    cov = sum(1 for v in comps_b.values() if v is not None) / len(comps_b)
    return sum(_s(v) * w[k] for k, v in comps_b.items()), cov


def _s(v) -> float:
    """Normalisasi komponen ke 0..1. None → 0 (dihitung, coverage menurun)."""
    if v is None:
        return 0.0
    try:
        return max(0.0, min(1.0, float(v)))
    except Exception:
        return 0.0


def observe(cfg, st, token16: str, symbol: str, live_px, bar=None,
            holders_delta=None, ts: float | None = None) -> None:
    """Titik wiring utama: dipanggil per token per cycle (pola K208 pair).
    Semua keputusan shadow di sini; TIDAK mengembalikan event apapun."""
    try:
        if not getattr(cfg, "gpt_entry_shadow_enabled", False):
            return
        _load_state()
        now = float(ts if ts is not None else time.time())
        live_px = _f(live_px)
        if live_px is None or live_px <= 0:
            return
        bars = list(getattr(st, "bars_4h", None) or [])
        if len(bars) < 16:
            return
        sym = str(symbol or token16[:8])

        # --- fitur -----------------------------------------------------------
        snap = _vr_snapshot(token16, now)
        vr = _f(snap.get("vr")) if snap else None
        bs = _f(snap.get("bs")) if snap else None
        sell_1m = _f(snap.get("sell_1m")) if snap else None
        sell_20m = _f(snap.get("sell_20m")) if snap else None
        exh = (1.0 if (sell_1m is not None and sell_20m is not None
                       and sell_20m > 0 and sell_1m < sell_20m / 20.0
                       and (bs is None or bs >= 1.0)) else
               (0.0 if (sell_1m is not None and sell_20m is not None) else None))
        hd = _f(holders_delta)
        liq = _f(getattr(st, "liquidity_usd", None))
        liq_ok = 1.0 if (liq is not None and liq >= LIQ_MIN_USD) else \
            (0.0 if liq is not None else None)
        atr = _atr14(bars)
        atr_ok = (1.0 if (atr and ATR_MIN_PCT <= atr / live_px * 100 <= ATR_MAX_PCT)
                  else (0.0 if atr else None))
        wf = _whale_flags(token16)

        feat = {"vr": vr, "holder": hd, "bs": bs, "exh": exh, "atr_ok": atr_ok,
                "liq_ok": liq_ok, "whale_accum": wf["whale_accum"] if wf["whale_cov"] else None,
                "whale_exit": wf["whale_exit"] if wf["whale_cov"] else False,
                "whale_cov": wf["whale_cov"]}

        # stage B (buyer dominance) — angka share
        stage_b_now = bool(bs is not None and bs >= BS_STAGE
                           and vr is not None and vr >= VR_MIN
                           and hd is not None and hd > HOLD_MIN)
        bar_idx = len(bars) - 1

        # stage C (breakout confirm) — resistance lokal 3 closed bar
        hi3 = max(b[-2] for b in bars[-4:-1]) if len(bars) >= 4 else None
        breakout = bool(hi3 and live_px >= hi3)
        no_chase = bool(hi3 and live_px <= hi3 * BREAK_CHASE_MAX)
        dist_block = bool(bs is not None and bs < BS_BLOCK)

        for engine in ("a", "b"):
            key = f"{engine}:{token16}"
            prev = _STATE.get(key) or {}
            score, cov = _score(engine, feat)
            stage = prev.get("stage", "-")

            if stage_b_now and stage != "B":
                _STATE[key] = {"stage": "B", "ts": now, "bar": bar_idx}
                _write({"event": "stage", "ts": now, "engine": engine,
                        "token16": token16, "symbol": sym, "stage": "B",
                        "score": round(score, 1), "cov": round(cov, 2)})
                _save_state()
                stage = "B"
            prev_b = _f(prev.get("bar")) if prev else None
            if stage_b_now:
                # stage B SEGAR di cycle ini (baru nyala atau tetap) →
                # same-cycle B→C transition sah (fix unit-test K218).
                prev_b = float(bar_idx)
            b_fresh = (prev_b is not None
                       and bar_idx - prev_b <= STAGE_B_TTL_BARS
                       and stage in ("B", "C"))
            if not stage_b_now and stage == "B":
                # degenerate: tetap simpan bar utk TTL, stage tetap B sampai
                # kedaluwarsa oleh b_fresh; tidak downcast eksplisit.
                pass

            can_buy = (b_fresh and breakout and no_chase and not dist_block
                       and score >= SCORE_ENTRY and feat["whale_exit"] is not True
                       and (feat["liq_ok"] != 0.0))
            if can_buy and stage != "C":
                _STATE[key] = {"stage": "C", "ts": now, "bar": bar_idx}
                alloc = ALLOC if score >= SCORE_FULL else (ALLOC[0], 0.0)
                _write({"event": "would_buy", "ts": now, "engine": engine,
                        "token16": token16, "symbol": sym, "px": live_px,
                        "score": round(score, 1), "cov": round(cov, 2),
                        "vr": vr, "bs": bs, "exh": exh, "atr_ok": atr_ok,
                        "liq_ok": liq_ok, "whale_cov": wf["whale_cov"],
                        "alloc_starter": REF_USD * alloc[0],
                        "alloc_addon": REF_USD * alloc[1]})
                # [K218 alert 01/12] ghost alert Telegram — pemberitahuan saja
                _tg_send(f"👻 [K218] would-buy ({engine.upper()}) {sym} @ ${live_px:.6g}"
                         f" | skor {score:.0f}/{SCORE_ENTRY:.0f} cov {cov:.2f}"
                         f" | alloc ${REF_USD*alloc[0]:.0f}+${REF_USD*alloc[1]:.0f}")
                _OPEN.setdefault(token16, []).append(
                    {"ts": now, "px": live_px, "engine": engine, "sym": sym})
                if len(_OPEN[token16]) > 8:
                    _OPEN[token16] = _OPEN[token16][-8:]
                _save_state()
        _maybe_pair(cfg, token16, live_px, now)
    except Exception:
        return


def _maybe_pair(cfg, token16: str, live_px, now: float) -> None:
    """Pairing forward would-buy 24-72j → fwd_ret NET cost (pola K208)."""
    try:
        px = _f(live_px)
        pend = _OPEN.get(token16) or []
        if not pend or px is None:
            return
        keep = []
        for rec in pend:
            age = now - float(rec.get("ts") or 0)
            if age < PAIR_MIN_AGE_S:
                keep.append(rec)
                continue
            if age > PAIR_MAX_AGE_S:
                continue  # kedaluwarsa tanpa pair (jujur: hilang)
            e = _f(rec.get("px"))
            if e:
                fwd = (px / e - 1) * 100.0 - COST_PCT
                _write({"event": "pair", "ts": now, "engine": rec.get("engine"),
                        "token16": token16, "symbol": rec.get("sym"),
                        "entry_px": e, "px_now": px,
                        "fwd_ret_pct": round(fwd, 2)})
                # [K218 alert 01/12] hasil pairing 24-72j — pemberitahuan saja
                _emo = "✅" if fwd > 0 else "🔻"
                _tg_send(f"{_emo} [K218] pair {rec.get('sym')} ({rec.get('engine','?').upper()})"
                         f" {(now-float(rec.get('ts') or 0))/3600:.0f}j | fwd NET {fwd:+.1f}%"
                         f" (${e:.4g} → ${px:.4g})")
        if keep:
            _OPEN[token16] = keep
        else:
            _OPEN.pop(token16, None)
        _save_state()
    except Exception:
        return


def load_vr_from_log(max_lines: int = 200) -> None:
    """Seed snapshot VR dari jsonl K215 saat boot (baris terakhir per token)."""
    try:
        p = ROOT / "logs" / "regime_vol_windows.jsonl"
        lines = p.read_text(errors="replace").splitlines()[-max_lines:]
        for l in lines:
            try:
                row = json.loads(l)
                if row.get("event") == "vr":
                    ingest_vr(row)
            except Exception:
                continue
    except Exception:
        return


def report() -> dict:
    """Ringkasan kecil untuk audit manual."""
    _load_state()
    stages = {}
    for k, v in _STATE.items():
        stages[v.get("stage", "-")] = stages.get(v.get("stage", "-"), 0) + 1
    return {"stages": stages, "open_pairs": sum(len(v) for v in _OPEN.values()),
            "vr_tokens": len(_VR)}
