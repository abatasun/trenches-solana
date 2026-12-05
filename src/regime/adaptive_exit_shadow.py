# -*- coding: utf-8 -*-
"""adaptive_exit_shadow.py — K214 (30/11): bayangan ADAPTIVE EXIT ala resep
ChatGPT (share 6b0c7977, bagian SL adaptif + emergency exit) — sisa resep yang
BELUM teruji setelah K211 memvonis TOLAK ladder partial-TP untuk RH.

RUANG LINGKUP (prereg docs/preregister_k214_adaptive_sl_3011.md):
  * HANYA logika SL dinamis + exit darurat distribusi. TP ladder 10/18/30
    TIDAK diuji lagi di sini (K211: TOLAK utk RH — trail murni menang OOS
    konsisten; SOL observe). Sisa posisi trailing tetap jalur live.
  * Posisi SEMUA regime dgn posisi nyata (strat.pos), bukan cuma C_POSTPUMP.

KEPUTUSAN COUNTERFACTUAL PER OBSERVASI (fill = harga live saat kondisi
terpenuhi, konserven dgn konvensi K204/K211 "fill saat kondisi terlihat";
BUKAN klaim path intra-interval):
  * T1 "would_sl_weak"    : momentum melemah (score<40) & pnl <= -5%  -> exit di live
  * T2 "would_sl_press"   : sell dominance (bs<0.8) & pnl <= -3%      -> exit di live
  * T3 "would_sl_whale"   : whale_exit (top10 delta <= -5pp, K212) & pnl <= -2% -> exit di live
  * T4 "would_exit_dist"  : whale_exit & bs<0.65 (dominance ekstrem)  -> exit APA PUN pnl
  * T5 "would_tp_weakmom" : score>=80 & pnl >= +30%                   -> exit di live (TP adaptif momentum kuat)

SKOR ADAPTIF (0-100, bobot share: volume 20/holder 15/pressure 25/whale 25/
exhaustion 15). Whale = komponen paling berat; tanpa data top10 → komponen 0
dan catatan honest `whale_cov` di setiap baris. Fill hanya bila kondisi harga
terpenuhi — skor cuma KUALIFIKASI, tak pernah jadi trigger sendirian.

CONVENSI PnL (waJIB dicek saat analisis): pnl_pct = (live/entry - 1)*100
BRUTO, tanpa biaya 0,9%. Net = bruto - 0,9 (mask cost 0,9% satu sisi).
Keputusan T2/T3 memakai NET (konsisten K208/K211); T4 tanpa syarat pnl.

SUMBER DATA (nol API baru):
  * vol_ratio, holders_delta : ctx snapshot per-event (sudah ada di engine)
  * bs ratio + exhaustion    : seller_exhaustion._FLOW (reuse, tanpa copy)
  * whale_exit               : whale_top10.latest_state (cache/delta K212)
  * harga                    : tick live engine / close nyata

Kontrak jsonl (logs/regime_adaptive_exit.jsonl):
  * event "tick"  : keputusan counterfactual yang terpicu (dedupe per fase).
  * event "close" : pasangan outcome exit NYATA + delta counterfactual
    cf_delta_pp = would_pct - outcome_pct (>0 = shadow lebih baik).
  * Fail-open: tak pernah raise. Rollback: adaptive_exit_shadow_enabled=False
    + restart (1 flag). NOL efek keputusan.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_adaptive_exit.jsonl"

# --- parameter baseline share (titik awal uji, BUKAN angka final) -----------
SL_WEAK_PCT = 5.0        # T2: momentum melemah -> SL efektif -5%
SL_PRESS_PCT = 3.0       # T3: sell dominance -> SL efektif -3%
SL_WHALE_PCT = 2.0       # T4: whale jual -> SL efektif -2%
BS_WEAK = 0.8            # sell dominance
BS_EXTREME = 0.65        # dominance ekstrem
SCORE_WEAK = 40.0        # momentum melemah
SCORE_STRONG = 80.0      # strong bullish
TP_STRONG_PCT = 30.0     # T5: TP adaptif momentum kuat
COST_PCT = 0.9           # biaya satu sisi (net = bruto - cost)

# bobot skor (share; whale 25 = risk override di sinyal, bukan di skor)
W = {"volume": 20.0, "holder": 15.0, "pressure": 25.0, "whale": 25.0,
     "exhaustion": 15.0}

# state in-memory: token16 -> rec
_SEEN: dict = {}
_SEEN_MAX = 4096


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def reset() -> None:
    """Reset state (dipakai test)."""
    _SEEN.clear()


def _write(row: dict) -> None:
    try:
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, separators=(",", ":")) + "\n")
    except Exception:
        pass


# --- sumber data reuse -------------------------------------------------------
def flow_snapshot(token16: str) -> dict:
    """bs ratio + sinyal exhaustion dari _FLOW K208 (reuse, tanpa copy data).

    Return {"bs": float|None, "exhaustion": bool} — exhaustion mengikuti
    konvensi share: bs >= 1.5 & sell tidak meningkat (delta_sellers <= 0).
    """
    out = {"bs": None, "exhaustion": False}
    try:
        from .seller_exhaustion import _FLOW
        rec = _FLOW.get(str(token16).lower()) or {}
        buy, sell = _f(rec.get("buy")), _f(rec.get("sell"))
        bs = round(buy / sell, 3) if (buy and sell and sell > 0) else None
        out["bs"] = bs
        d_sel = rec.get("d_sellers")
        d_sel = _f(d_sel) if d_sel is not None else None
        out["exhaustion"] = bool(bs is not None and bs >= 1.5
                                 and (d_sel is None or d_sel <= 0))
    except Exception:
        pass
    return out


def whale_state(token16: str) -> dict:
    """Sinyal whale dari whale_top10 (K212): terakhir whale_exit / delta.

    Return {"whale_exit": bool, "delta": float|None, "cov": bool} — cov=True
    bila data top10 token ini pernah terukur (coverage jujur).
    """
    out = {"whale_exit": False, "delta": None, "cov": False}
    try:
        from .whale_top10 import _CACHE
        rec = _CACHE.get(str(token16)) or {}
        if rec.get("top10") is not None:
            out["cov"] = True
        out["delta"] = _f(rec.get("delta"))
        out["whale_exit"] = bool(rec.get("whale_exit"))
    except Exception:
        pass
    return out


def compute_score(vol_ratio=None, holders_delta=None, bs=None,
                  exhaustion=False, whale=None) -> tuple:
    """Skor adaptif 0-100 (bobot share). Return (score, coverage_dict).

    Komponen tanpa data = 0 poin (jujur kosong); coverage dicatat per baris.
    """
    cov = {"vr": vol_ratio is not None, "hold": holders_delta is not None,
           "bs": bs is not None, "whale": bool(whale and whale.get("cov"))}
    score = 0.0
    if vol_ratio is not None:
        vr = float(vol_ratio)
        score += W["volume"] * (1.0 if vr >= 2.0 else (0.5 if vr >= 0.7 else 0.0))
    if holders_delta is not None:
        hd = float(holders_delta)
        score += W["holder"] * (1.0 if hd > 0 else (0.5 if hd == 0 else 0.0))
    if bs is not None:
        score += W["pressure"] * (1.0 if bs >= 1.5 else (0.5 if bs >= 0.8 else 0.0))
    if whale is not None and whale.get("cov"):
        d = whale.get("delta")
        if d is not None:
            score += W["whale"] * (1.0 if d >= 5.0 else (0.5 if d > -5.0 else 0.0))
    if exhaustion:
        score += W["exhaustion"]
    if whale is not None and whale.get("whale_exit"):
        score = min(score, 19.0)  # risk override: distribusi = maks 19 (TOTAL)
    return round(min(score, 100.0), 1), cov


def _decide(pnl_net, pnl_bruto, score, bs, whale) -> str | None:
    """Urutan prioritas trigger (whale dulu = risk override)."""
    try:
        if whale and whale.get("whale_exit") and bs is not None \
                and float(bs) < BS_EXTREME:
            return "would_exit_dist"          # T4: exit apa pun pnl
        if whale and whale.get("whale_exit") and pnl_net is not None \
                and pnl_net <= -SL_WHALE_PCT:
            return "would_sl_whale"           # T3
        if bs is not None and float(bs) < BS_WEAK and pnl_net is not None \
                and pnl_net <= -SL_PRESS_PCT:
            return "would_sl_press"           # T2
        if score < SCORE_WEAK and pnl_net is not None \
                and pnl_net <= -SL_WEAK_PCT:
            return "would_sl_weak"            # T1
        if score >= SCORE_STRONG and pnl_bruto is not None \
                and pnl_bruto >= TP_STRONG_PCT:
            return "would_tp_weakmom"         # T5
    except Exception:
        return None
    return None


_WOULD_PCT = {"would_sl_weak": -SL_WEAK_PCT, "would_sl_press": -SL_PRESS_PCT,
              "would_sl_whale": -SL_WHALE_PCT, "would_exit_dist": None,
              "would_tp_weakmom": TP_STRONG_PCT}


def observe_tick(cfg, token16: str, symbol: str, regime: str, live_px,
                 entry_px, vol_ratio=None, holders_delta=None, bars=None,
                 mfe_pct=None, ts: float | None = None) -> dict | None:
    """Keputusan counterfactual SL adaptif utk 1 posisi per observasi.

    Dipanggil engine tiap tick posisi terbuka (dan pas BUY). Log-only.
    """
    try:
        if not getattr(cfg, "adaptive_exit_shadow_enabled", False):
            return None
        ep, lp = _f(entry_px), _f(live_px)
        if not ep or ep <= 0 or not lp or lp <= 0:
            return None
        tok = str(token16)
        now = float(ts if ts is not None else time.time())
        rec = _SEEN.get(tok)
        if rec is None or rec.get("entry_px") != ep:
            if len(_SEEN) >= _SEEN_MAX:
                _SEEN.clear()
            rec = _SEEN[tok] = {"entry_px": ep, "fired": {}}
        pnl_bruto = (lp / ep - 1.0) * 100.0
        pnl_net = pnl_bruto - COST_PCT
        fl = flow_snapshot(tok)
        wh = whale_state(tok)
        score, cov = compute_score(vol_ratio=vol_ratio,
                                   holders_delta=holders_delta,
                                   bs=fl.get("bs"),
                                   exhaustion=fl.get("exhaustion"),
                                   whale=wh)
        act = _decide(pnl_net, pnl_bruto, score, fl.get("bs"), wh)
        if act and not rec["fired"].get(act):
            rec["fired"][act] = True
            # [K214] simpan kondisi saat trigger — dipakai observe_close utk
            # would T4/T5 (fill di harga kondisi terlihat, bukan level tetap).
            rec["trigger_px"] = lp
            rec["trigger_pnl"] = round(pnl_bruto, 2)
            rec["trigger_ts"] = round(now, 1)
            row = {
                "ts": round(now, 1),
                "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
                "event": "tick", "action": act,
                "token16": tok, "symbol": str(symbol or ""),
                "regime": str(regime or ""),
                "entry_px": ep, "live_px": lp,
                "pnl_bruto_pct": round(pnl_bruto, 2),
                "pnl_net_pct": round(pnl_net, 2),
                "score": score, "bs": fl.get("bs"),
                "vol_ratio": _f(vol_ratio), "holders_delta": _f(holders_delta),
                "whale_exit": bool(wh.get("whale_exit")),
                "whale_delta": wh.get("delta"), "whale_cov": cov["whale"],
                "cov": cov, "bars": _f(bars), "mfe_pct": _f(mfe_pct),
            }
            _write(row)
            return row
        return None
    except Exception:
        return None


def observe_close(cfg, token16: str, symbol: str, regime: str,
                  exit_reason: str = "", outcome_pct=None, usd=None,
                  mfe_pct=None, ts: float | None = None) -> bool:
    """Pasangkan outcome exit NYATA dgn trigger shadow yang pernah terpicu.

    cf_delta_pp = would - actual. would_exit_dist = exit di harga kondisi
    terlihat (live saat T4 terpicu — disimpan di fired), bukan angka tetap.
    """
    try:
        if not getattr(cfg, "adaptive_exit_shadow_enabled", False):
            return False
        tok = str(token16)
        rec = _SEEN.pop(tok, None)
        if not rec:
            return False
        out = _f(outcome_pct)
        fired = rec.get("fired") or {}
        first = None
        for act in ("would_exit_dist", "would_sl_whale", "would_sl_press",
                    "would_sl_weak", "would_tp_weakmom"):
            if fired.get(act):
                first = act
                break
        would = None
        cf_delta = None
        if first:
            # T1-T3: konvensi share — stop = LEVEL HARGA tetap dari entry
            # (dipicu tick live, fill di level). T4/T5: fill di harga kondisi
            # terlihat (trigger_pnl, konvensi K211 fill=close).
            if first == "would_exit_dist":
                would = _f(rec.get("trigger_pnl"))
            else:
                would = _WOULD_PCT.get(first)
            if would is not None and out is not None:
                cf_delta = round(float(would) - float(out), 2)
        row = {
            "ts": round(float(ts if ts is not None else time.time()), 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(
                float(ts if ts is not None else time.time()))),
            "event": "close", "token16": tok,
            "symbol": str(symbol or ""), "regime": str(regime or ""),
            "exit_reason": str(exit_reason or "")[:80],
            "outcome_pct": out, "usd": _f(usd), "mfe_pct": _f(mfe_pct),
            "entry_px": rec.get("entry_px"),
            "would_first": first, "would_pct": would,
            "cf_delta_pp": cf_delta,
        }
        _write(row)
        return True
    except Exception:
        return None


def report() -> dict:
    """Ringkasan state (utk alat laporan/manual)."""
    acts = {}
    for r in _SEEN.values():
        for a in (r.get("fired") or {}):
            acts[a] = acts.get(a, 0) + 1
    return {"tracked": len(_SEEN), "fired": acts}
