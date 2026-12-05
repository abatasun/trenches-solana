# -*- coding: utf-8 -*-
"""shadow_ind_exit.py — K143 (04/11): snapshot indikator momentum per BAR utk
posisi OPEN (semua regime). LOG-ONLY, NOL GATE (pola K139/K137).

Isi per baris: RSI-14 + price-change 1/3 bar + vol_ratio (MURNI dari st.bars_4h,
nol API baru) + buy/sell vol ratio DexScreener (bs_m5/m15/h1) dengan pacing
ketat min 6s antar fetch (K140 reuse _fetch_ds_txns; kuota DS 300 req/menit —
posisi open ±10-30, cycle 60 menit, jauh di bawah budget).

Tujuan: dataset FORWARD utk menguji kandidat exit/TP berbasis indikator
(signal-flip: RSI turun + bs<1 + PC negatif) vs exit aktual (trail/TP/SL) —
counterfactual dihitung OFFLINE oleh analyzer, bukan di engine. Latar:
K68 lahir dari 11/14 exit TRAIL C negatif (med -15,3%) = trail reaktif murni.

Kontrak keselamatan (pola shadow_exit/shadow_ind_entry):
  * TIDAK mengubah keputusan trading — hanya append logs/regime_shadow_ind_exit.jsonl.
  * Fail-open: semua error ditelan (return None); DS gagal/lewat pacing → bs=None.
  * Dedupe per (token16, bar_ts) — aman utk sweep berulang bar yang sama (B2).
  * Rollback: config.shadow_ind_exit_enabled=False + restart (1 flag).

K185a (16/11, hasil investigasi bs kosong): DS KINI TIDAK PUNYA window m15 —
respons hanya m5/h1/h6/h24 (dicek live 16/11, 5 token; volume & priceChange
idem). bs_m15 = None PASTI (bukan 429/pacing). Perbaikan mapping: bs_m15 →
turunan m5/h1 tidak mungkin → pakai m5 (net-sell terbaru, paling cepat) +
h1 tetap; aturan FF yang membaca bs_m15 kini membaca **bs_m5** (semantik
"flip 2 periode" = m5 vs h1: m5<1 DAN h1<1 = jual mendominasi cepat+jam).
ds_flow = vol_m5/(vol_m5+vol_h1) (window m15 tak ada — rasio m5/h1 tetap
mengukur akselerasi menyusut, <0,5 semantik sama). Data lama tidak diubah;
kolom tambahan mulai baris berikutnya. Rollback: flag=False (sama K184).
sm_exit agregat (gmgn_signals.sm_exit_signal: >=3 SM jual token sama) masuk
kolom sm_sells/sm_usd — dibaca dari cache JSON gmgn_signals.jsonl yang SUDAH
ada (dipakai trenches scanner), NOL call GMGN baru; kosong = cache basi/kosong.
Kolom baru murni tambahan di belakang row lama (konsumen lama tak rusak).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_ind_exit.jsonl"

SEEN: set = set()
SEEN_MAX = 8192

_DS_MIN_INTERVAL_S = 6.0
_DS_LAST = {"ts": 0.0}

# indirection utk test (monkeypatch tanpa network)
_ds_fetch = None  # diisi lazy dari shadow_bs_fetch._fetch_ds_txns


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def _bars_snapshot(bars) -> dict:
    """RSI-14 + PC1/PC3 + vol_ratio dari bars_4h [ts,o,h,l,c,v] — formula sama
    engine/shadow_ind_entry (vr = avg3/avg6). Semua None bila data kurang."""
    closes = [_f(b[4]) for b in (bars or []) if len(b) >= 5 and _f(b[4])]
    out = {"rsi14": None, "pc1_pct": None, "pc3_pct": None, "vol_ratio": None}
    try:
        from .shadow_ind_entry import rsi14_wilder
        out["rsi14"] = rsi14_wilder(closes) if len(closes) >= 15 else None
    except Exception:
        pass
    if len(closes) >= 2 and closes[-2]:
        out["pc1_pct"] = round((closes[-1] / closes[-2] - 1) * 100, 2)
    if len(closes) >= 4 and closes[-4]:
        out["pc3_pct"] = round((closes[-1] / closes[-4] - 1) * 100, 2)
    if len(bars or []) >= 9:
        vols = [_f(b[5]) for b in bars]
        rec, pri = vols[-3:], vols[-9:-3]
        if all(v is not None for v in rec) and sum(v or 0 for v in pri):
            out["vol_ratio"] = round((sum(rec) / 3) / (sum(pri) / 6), 2)
    return out


def _ds_ratio_paced(token_full: str) -> dict:
    """Fetch DexScreener dgn pacing global min 6s. Lewat pacing / error → {}."""
    global _ds_fetch
    try:
        now = time.time()
        if now - _DS_LAST["ts"] < _DS_MIN_INTERVAL_S:
            return {}
        _DS_LAST["ts"] = now
        if _ds_fetch is None:
            from .shadow_bs_fetch import _fetch_ds_txns as _fn
            _ds_fetch = _fn
        return _ds_fetch(token_full) or {}
    except Exception:
        return {}


def _sm_exit_from_cache(token16: str) -> tuple[int | None, float | None]:
    """[K184] Baca agregat sm_exit terbaru token dari cache gmgn_signals.jsonl
    (diproduksi gmgn_signals.run_all via cron/manual — NOL call GMGN di sini).
    Return (n_sm_sells, total_usd) atau (None, None) bila cache kosong/basi."""
    try:
        best = None
        p = ROOT / "logs" / "gmgn_signals.jsonl"
        if not p.exists():
            return (None, None)
        now = time.time()
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or '"sm_exit"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if d.get("kind") != "sm_exit":
                    continue
                tok = str(d.get("token") or "")
                if tok[:16] != str(token16):
                    continue
                ts = _f(d.get("ts")) or 0.0
                if now - ts > 24 * 3600.0:      # cache >24j = basi
                    continue
                if best is None or ts > best[0]:
                    n = d.get("n_sm_sells")
                    usd = d.get("total_usd")
                    best = (ts, int(n) if n is not None else None,
                            float(usd) if usd is not None else None)
        if best is None:
            return (None, None)
        return (best[1], best[2])
    except Exception:
        return (None, None)


def _gt_flow_from_cache(token16: str) -> dict:
    """[K185b] Agregat flow GT terakhir utk token dari cache gt_flow_cache.jsonl
    (diproduksi tools/gt_flow_recent.py via cron — NOL call GT di sini).
    Return vr_usd_/vbuy_/vsell_ {m5,m15,h1} + gt_trades_n, atau {} bila cache
    kosong/basi (>2 jam). Kunci terbaru per token16 (dedupe multi-run)."""
    try:
        p = ROOT / "logs" / "gt_flow_cache.jsonl"
        if not p.exists():
            return {}
        now = time.time()
        best = None
        best_ts = 0.0
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or '"vr_usd_' not in line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if str(d.get("token16") or "") != str(token16):
                    continue
                ts = _f(d.get("ts")) or 0.0
                if now - ts > 2 * 3600.0:      # cache >2 jam = basi
                    continue
                if ts > best_ts:
                    best_ts = ts
                    best = d
        if not best:
            return {}
        out = {"_ts": best_ts}
        for k in ("vr_usd_m5", "vr_usd_m15", "vr_usd_h1",
                  "vbuy_m5", "vbuy_m15", "vbuy_h1",
                  "vsell_m5", "vsell_m15", "vsell_h1", "gt_trades_n"):
            if k in best:
                out[k] = best[k]
        return out
    except Exception:
        return {}


def observe_bar(cfg, st, token16: str, symbol: str, regime: str, pos,
                live_px, token_full: str, bar_ts=None,
                ts: float | None = None) -> dict | None:
    """Catat snapshot indikator utk 1 posisi open pada bar ini. Aman: tak pernah raise."""
    try:
        if not getattr(cfg, "shadow_ind_exit_enabled", False):
            return None
        if pos is None or not token_full:
            return None
        now = float(ts if ts is not None else time.time())
        bts = _f(bar_ts) or 0.0
        k = (str(token16), int(bts))
        if k in SEEN:
            return None
        SEEN.add(k)
        if len(SEEN) > SEEN_MAX:
            SEEN.clear()

        ind = _bars_snapshot(getattr(st, "bars_4h", None) or [])
        entry = _f(getattr(pos, "price", None))
        live = _f(live_px)
        pnl = round((live / entry - 1) * 100.0, 2) if (live and entry and entry > 0) else None
        ds = _ds_ratio_paced(token_full)
        # [K184 16/11] flow-snapshot dari respons DS sama + sm-exit cache (NOL call baru)
        flow_on = bool(getattr(cfg, "shadow_ind_exit_flow_enabled", False)) and bool(
            getattr(cfg, "shadow_vol_snapshot_enabled", False))
        row = {
            "ts": round(now, 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "token16": str(token16),
            "symbol": str(symbol or ""),
            "regime": str(regime or ""),
            "bar_ts": bts or None,
            "pos_bars": _f(getattr(pos, "bars", None)),
            "entry_px": entry,
            "live_px": live,
            "pnl_pct": pnl,
            "rsi14": ind["rsi14"],
            "pc1_pct": ind["pc1_pct"],
            "pc3_pct": ind["pc3_pct"],
            "vol_ratio": ind["vol_ratio"],
            "bs_m5": ds.get("bs_m5"),
            "bs_m15": ds.get("bs_m15"),
            "bs_h1": ds.get("bs_h1"),
            "liq_usd": ds.get("liq_usd"),
            "ds_fetched": bool(ds),
            "n_bars": len(getattr(st, "bars_4h", None) or []),
        }
        if flow_on:
            # tx-count mentah + volume USD + priceChange per window (respons sama)
            # [K185a] DS tak punya m15 (live 16/11) → mapping m5+h1 saja;
            # ds_flow = vol_m5/(vol_m5+vol_h1) — akselerasi menyusut <0,5 semantik sama.
            for w in ("m5", "h1"):
                row[f"buys_{w}"] = ds.get(f"buys_{w}")
                row[f"sells_{w}"] = ds.get(f"sells_{w}")
                row[f"vol_{w}"] = ds.get(f"vol_{w}")
                row[f"chg_{w}"] = ds.get(f"chg_{w}")
            v5, v1 = _f(ds.get("vol_m5")), _f(ds.get("vol_h1"))
            row["ds_flow"] = round(v5 / (v5 + v1), 2) if (v5 is not None and v1 is not None and (v5 + v1) > 0) else None
            sm_n, sm_usd = _sm_exit_from_cache(token16)
            row["sm_sells"] = sm_n
            row["sm_usd"] = sm_usd
            # [K185b] flow GT dari cache (vr_usd USD-weighted — sumber flip FF1/FF3
            # sejak DS tanpa m15); kosong bila cache basi/kosong (fail-open).
            gt_on = bool(getattr(cfg, "shadow_gt_flow_enabled", True))
            if gt_on:
                gtf = _gt_flow_from_cache(token16)
                row["gt_flow_age_s"] = (round(time.time() - (gtf.get("_ts") or 0), 0)
                                        if gtf.get("_ts") else None)
                for k, v in gtf.items():
                    if not k.startswith("_"):
                        row[k] = v
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=True) + "\n")
        return row
    except Exception:
        return None


def reset() -> None:
    """Test helper: lupakan dedupe + pacing."""
    SEEN.clear()
    _DS_LAST["ts"] = 0.0
