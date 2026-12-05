# -*- coding: utf-8 -*-
"""seller_exhaustion.py — K208 (29/11): bayangan Seller Exhaustion & Buyer
Dominance utk kandidat ENTRY (bukan TP/SL — exit tetap framework eksisting).
[K209 30/11] PORT ke SOL (clone trenches-solana): modul identik, wiring di
regime_live_sol — satu stream K28 dipakai bersama. Log-only, nol gate.

Sumber ide: share ChatGPT operator 29/11. Angka di share TIDAK dipakai —
semua threshold di sini = hipotesis prereg utk diuji FORWARD (lihat
docs/preregister_k208_exhaustion_2911.md).

DATA: nol API baru. Reuse stream trades K28 (`gmgn-cli track smartmoney`,
1 call/cycle yang sudah jalan) → agregat buy/sell USD + maker unik per token,
disimpan antar-cycle utk delta penjual. Snapshot kandidat dari TokenState
(vol_ratio, Δholders, absorb, lower-highs, mcap, liq) — semua sudah dihitung.

KONTRAK jsonl (logs/regime_seller_exhaustion.jsonl):
  * event "flow" : per cycle per token di stream K28 (buy/sell/bs_ratio/
    sellers/buyers/delta_sellers).
  * event "cand" : per kandidat BUY (semua regime) SEBELUM gate K84 — fitur
    + se_score 0-100 (HIPOTESIS, bukan keputusan).
  * event "pair" : kandidat berumur 20-72j dipasangkan dgn harga live saat
    token discan lagi → fwd_ret_pct 24-72j (pengganti exit; modul tak trading).
  * Fail-open: tak pernah raise. Rollback: seller_exhaustion_enabled=False
    + restart (1 flag). NOL efek keputusan.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_seller_exhaustion.jsonl"
FLOW_PATH = ROOT / "logs" / "k208_flow_history.json"

FLOW_TTL_S = 48 * 3600.0
PAIR_MIN_AGE_S = 20 * 3600.0   # cand dipasangkan setelah ≥20j (ret 24-72j)
PAIR_MAX_AGE_S = 72 * 3600.0
COST_PCT = 0.9                 # all-in cost — semua fwd_ret NET cost ini

# bobot se_score (hipotesis prereg, diukur bukan divonis)
# [K208v2 29/11] ditambah CVD/absorption/Δbuyers (ide ChatGPT, gratis dari
# data yang sama) — TOTAL masih ≤100, semua jendela = per-cycle hourly.
_W_BS, _W_DSELL, _W_DHOLD, _W_VR, _W_LIQ = 30.0, 20.0, 10.0, 10.0, 10.0
_W_CVD, _W_ABSORB, _W_DBUY = 10.0, 5.0, 5.0

# proxy absorption: sell_usd cycle ini besar (>= $2.000) TAPI harga live hanya
# bergerak <= 1% vs cycle lalu → tekanan jual terserap (prereg: indikasi, bukan
# bukti). Threshold awal = hipotesis, diukur forward.
ABSORB_MIN_SELL_USD = 2_000.0
ABSORB_MAX_MOVE_PCT = 1.0


def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def reset() -> None:
    """Reset state (dipakai test)."""
    _FLOW.clear()


# ---- flow history antar-cycle (in-memory + persist ringan) ----------------
_FLOW: dict = {}  # token16 -> {ts, buy, sell, sellers, buyers}


def _load_flow() -> None:
    try:
        if FLOW_PATH.exists():
            d = json.loads(FLOW_PATH.read_text(encoding="utf-8")) or {}
            now = time.time()
            for k, v in d.items():
                if isinstance(v, dict) and now - float(v.get("ts") or 0) < FLOW_TTL_S:
                    _FLOW[k] = v
    except Exception:
        pass


def _save_flow() -> None:
    try:
        now = time.time()
        fresh = {k: v for k, v in _FLOW.items()
                 if now - float(v.get("ts") or 0) < FLOW_TTL_S}
        FLOW_PATH.write_text(json.dumps(fresh), encoding="utf-8")
    except Exception:
        pass


_load_flow()


def observe_flow(trades: list, ts: float | None = None) -> int:
    """Agregat stream trades K28 → event "flow" per token + update history.

    trades = list mentah dari gmgn-cli smartmoney (sudah difilter window di
    pemanggil tidak perlu — filter di sini dgn TTL flow). Return jumlah token.
    Log-only, fail-open.
    """
    try:
        now = float(ts if ts is not None else time.time())
        agg: dict = {}
        for t in trades or []:
            try:
                ts_t = _f((t or {}).get("timestamp"))
                if ts_t is None or now - ts_t > FLOW_TTL_S:
                    continue
                addr = str((t or {}).get("base_address") or "").lower()
                if not addr or addr == "0x" + "0" * 40:
                    continue
                a = agg.setdefault(addr[:16], {"buy": 0.0, "sell": 0.0,
                                               "sellers": set(), "buyers": set(),
                                               "symbol": ""})
                amt = _f((t or {}).get("amount_usd")) or 0.0
                if (t or {}).get("side") == "buy":
                    a["buy"] += amt
                    if (t or {}).get("maker"):
                        a["buyers"].add(t["maker"])
                else:
                    a["sell"] += amt
                    if (t or {}).get("maker"):
                        a["sellers"].add(t["maker"])
                a["symbol"] = ((t or {}).get("base_token") or {}).get("symbol") or a["symbol"]
            except Exception:
                continue
        n = 0
        for tok, a in agg.items():
            prev = _FLOW.get(tok) or {}
            prevprev = _FLOW.get(tok + "|prev") or {}
            d_sellers = (int(prev.get("n_sellers") or 0)
                         - int(prevprev.get("n_sellers") or 0)
                         if (prev and prevprev) else None)
            # [K208v2 29/11] fitur ChatGPT yang gratis dari data yang sama:
            # d_buyers  = delta wallet pembeli unik antar-cycle
            # cvd       = buy - sell (USD, cycle ini) — CVD antar-cycle
            # cvd_sign_flip = CVD negatif → non-negatif (balik arah)
            d_buyers = (int(prev.get("n_buyers") or 0)
                        - int(prevprev.get("n_buyers") or 0)
                        if (prev and prevprev) else None)
            if prev:
                _FLOW[tok + "|prev"] = prev  # simpan utk delta 2-titik
            _cvd = round(a["buy"] - a["sell"], 2)
            _prev_cvd = _f(prev.get("cvd"))
            rec = {"ts": round(now, 1),
                   "buy": round(a["buy"], 2), "sell": round(a["sell"], 2),
                   "n_sellers": len(a["sellers"]), "n_buyers": len(a["buyers"]),
                   "d_sellers": d_sellers, "d_buyers": d_buyers,
                   "cvd": _cvd,
                   "cvd_flip": bool(_prev_cvd is not None and _prev_cvd < 0
                                    and _cvd >= 0)}
            _FLOW[tok] = rec
            row = {"ts": round(now, 1),
                   "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
                   "event": "flow", "token16": tok, "symbol": str(a["symbol"] or ""),
                   "buy_usd": rec["buy"], "sell_usd": rec["sell"],
                   "bs_ratio": round(a["buy"] / a["sell"], 3) if a["sell"] > 0 else None,
                   "sellers": len(a["sellers"]), "buyers": len(a["buyers"]),
                   "delta_sellers": d_sellers, "delta_buyers": d_buyers,
                   "cvd": _cvd, "cvd_flip": rec["cvd_flip"]}
            _write(row)
            n += 1
        if n:
            _save_flow()
        return n
    except Exception:
        return 0


def se_score(bs_ratio, delta_sellers, holders_delta, vol_ratio, liq_usd,
             cvd=None, cvd_flip=None, delta_buyers=None, absorb=False) -> float:
    """Skor heuristik 0-100 (HIPOTESIS prereg — bukan keputusan, bukan gate).

    [K208v2] bobot direvisi dgn CVD/absorption/Δbuyers (ide share ChatGPT):
    bs 30 + d_sell 20 + d_hold 10 + vr 10 + liq 10 + cvd 10 + absorb 5 +
    d_buy 5 = 100 max. Semua komponen jujur kosong bila datanya kosong.
    """
    s = 0.0
    if _f(bs_ratio) is not None and _f(bs_ratio) >= 1.5:
        s += _W_BS
    if delta_sellers is not None and delta_sellers <= 0:
        s += _W_DSELL
    if _f(holders_delta) is not None and _f(holders_delta) > 0:
        s += _W_DHOLD
    if _f(vol_ratio) is not None and _f(vol_ratio) >= 0.8:
        s += _W_VR
    if _f(liq_usd) is not None and _f(liq_usd) >= 30_000:
        s += _W_LIQ
    if cvd_flip or (_f(cvd) is not None and _f(cvd) > 0):
        s += _W_CVD
    if absorb:
        s += _W_ABSORB
    if delta_buyers is not None and delta_buyers > 0:
        s += _W_DBUY
    return min(s, 100.0)


def observe_candidate(cfg, token16: str, symbol: str, regime: str,
                      holders_delta=None, vol_ratio=None, liq_usd=None,
                      mcap_usd=None, absorb_bars=None, lower_highs=None,
                      b_quality_fail: bool = False,
                      live_px=None, px_prev=None,
                      ts: float | None = None) -> dict | None:
    """Snapshot kandidat BUY (event "cand") + pairing forward (event "pair").

    Dipanggil di blok BUY SEBELUM gate K84 — snapshot apa adanya, NOL gate.
    live_px = harga live sekarang (utk proxy absorption vs px_prev cycle lalu).
    Log-only, fail-open.
    """
    try:
        if not getattr(cfg, "seller_exhaustion_enabled", False):
            return None
        now = float(ts if ts is not None else time.time())
        # [K209b 30/11] FIX case-mismatch: flow key selalu LOWERCASE (addr.lower()
        # di observe_flow), cand call-site pakai case asli mint → _FLOW.get(tok)
        # selalu kosong → fresh=False permanen → 60/100 bobot skor mati +
        # has_signal mustahil True. Normalisasi kunci di sisi modul.
        tok = str(token16).lower()
        prev = _FLOW.get(tok) or {}
        prev_ts = _f(prev.get("ts"))
        fresh = bool(prev_ts and now - prev_ts <= FLOW_TTL_S)
        buy, sell = _f(prev.get("buy")), _f(prev.get("sell"))
        bs = round(buy / sell, 3) if (buy and sell and sell > 0) else None
        d_sel = (_f(prev.get("d_sellers")) if fresh else None)
        # [K208v2] fitur baru dari flow history — jujur kosong bila tak fresh
        cvd = (_f(prev.get("cvd")) if fresh else None)
        cvd_flip = (bool(prev.get("cvd_flip")) if fresh else False)
        d_buy = (_f(prev.get("d_buyers")) if fresh else None)
        # proxy absorption: perlu sell cycle ini + pergerakan harga antar-cycle.
        # Harga: prev_px disimpan oleh observe_price/note_entry_price terakhir;
        # px_now dari argumen live_px (opsional).
        absorb = False
        px_move_pct = None
        _pp = _f(px_prev) or _f(prev.get("px"))
        if fresh and sell is not None and sell >= ABSORB_MIN_SELL_USD \
                and _f(live_px) and _pp:
            try:
                px_move_pct = abs(_f(live_px) / _pp - 1) * 100
                absorb = px_move_pct <= ABSORB_MAX_MOVE_PCT
            except Exception:
                absorb = False
        score = se_score(bs, d_sel, holders_delta, vol_ratio, liq_usd,
                         cvd=cvd, cvd_flip=cvd_flip, delta_buyers=d_buy,
                         absorb=absorb)
        sig = bool(bs is not None and bs >= 1.5 and d_sel is not None
                   and d_sel <= 0 and (cvd is not None and cvd > 0))
        row = {"ts": round(now, 1),
               "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
               "event": "cand", "token16": tok, "symbol": str(symbol or ""),
               "regime": str(regime or ""),
               "flow_fresh": fresh, "bs_ratio": bs, "delta_sellers": d_sel,
               "cvd": cvd, "cvd_flip": cvd_flip, "delta_buyers": d_buy,
               "absorb": absorb, "px_move_pct": (round(px_move_pct, 2)
                                                 if px_move_pct is not None else None),
               "holders_delta": _f(holders_delta), "vol_ratio": _f(vol_ratio),
               "liq_usd": _f(liq_usd), "mcap_usd": _f(mcap_usd),
               "absorb_bars": _f(absorb_bars), "lower_highs": _f(lower_highs),
               "b_quality_fail": bool(b_quality_fail),
               "se_score": score, "has_signal": sig}
        _write(row)
        # [K209c 30/11] FIX pairing-mati: sebelumnya _CAND[tok] di-REPLACE penuh
        # tiap observasi → c["ts"] selalu now → age di _maybe_pair selalu 0 →
        # await_px tak pernah ter-set → event "pair" mustahil (bukti RH
        # produksi: 51 cand, 0 pair). Pertahankan ts & entry_px kandidat
        # pertama; score/signal/regime/symbol tetap di-refresh. entry_px
        # berlanjut via note_entry_price() yang dipanggil call-site.
        _old = _CAND.get(tok) or {}
        _CAND[tok] = {"ts": _old.get("ts", now), "score": score, "signal": sig,
                      "regime": str(regime or ""),
                      "symbol": str(symbol or _old.get("symbol") or ""),
                      "entry_px": _old.get("entry_px"),
                      "await_px": _old.get("await_px", False),
                      "paired": _old.get("paired", False)}
        _maybe_pair(tok, now)
        return row
    except Exception:
        return None


# ---- pairing forward -------------------------------------------------------
# [K216 02/12] _CAND kini DIPERSIST ke CAND_PATH (pola _FLOW) — dulu in-memory
# saja: engine restart menghapus ts/entry_px/flag kandidat yang menunggu pair
# (window 20-72j) → event "pair" mustahil meski kandidat masih dalam window.
# Pairing kini tahan restart/crash/reboot. Rollback: hapus 2 fungsi _load/_save
# + 2 pemanggilannya; perilaku lain tak berubah.
_CAND: dict = {}  # token16 -> {ts, score, signal, regime, entry_px, await_px, paired}
CAND_PATH = ROOT / "logs" / "k208_cand_state.json"


def _load_cand() -> None:
    """Muat kandidat dari disk. Kandidat >72j TIDAK dibuang di sini — umur
    divalidasi ulang di _maybe_pair/observe_price (anti race); yang kadaluarsa
    hanya tidak pernah dipasangkan dan nanti tertimpa observasi baru."""
    try:
        if CAND_PATH.exists():
            d = json.loads(CAND_PATH.read_text(encoding="utf-8")) or {}
            for k, v in d.items():
                if isinstance(v, dict):
                    _CAND[k] = v
    except Exception:
        pass


def _save_cand() -> None:
    try:
        # buang yang sudah paired (riwayatnya ada di jsonl) & >7j tanpa update
        now = time.time()
        keep = {}
        for k, v in _CAND.items():
            if v.get("paired"):
                continue
            if now - float(v.get("ts") or 0) > 7 * 86400:
                continue
            keep[k] = v
        tmp = CAND_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(keep), encoding="utf-8")
        os.replace(tmp, CAND_PATH)
    except Exception:
        pass


_load_cand()


def _maybe_pair(tok: str, now: float) -> None:
    """Tandai cand berumur 20-72j yg belum dipasang → menunggu harga live.

    observe_price() yang mengonfirmasi dgn cek umur ulang (sumber kebenaran
    umur ada di sini saat observe_candidate dipanggil; observe_price juga
    validasi ulang — anti race).
    """
    try:
        c = _CAND.get(tok)
        if not c or c.get("paired"):
            return
        age = now - float(c.get("ts") or 0)
        if PAIR_MIN_AGE_S <= age <= PAIR_MAX_AGE_S:
            c["await_px"] = True  # pemanggil konfirmasi dgn observe_price()
            _save_cand()
    except Exception:
        pass


def observe_price(cfg, token16: str, live_px, ts: float | None = None) -> dict | None:
    """Lengkapi pairing: cand berumur 20-72j + harga live sekarang.

    Entry px = harga cand saat itu (disimpan observer engine memanggil
    observe_candidate dgn ev_price). Return row "pair" bila lengkap.
    [K208v2] sekalian simpan harga live ke rec flow (px) — bahan proxy
    absorption cycle berikutnya.
    """
    try:
        if not getattr(cfg, "seller_exhaustion_enabled", False):
            return None
        now = float(ts if ts is not None else time.time())
        # [K209b 30/11] FIX case-mismatch: flow & cand key selalu LOWERCASE —
        # normalisasi di sisi modul biar aman thd case pemanggil mana pun.
        tok = str(token16).lower()
        lp = _f(live_px)
        if lp and lp > 0:
            _rec = _FLOW.get(tok)
            if _rec is not None:
                _rec["px"] = lp  # bahan absorption antar-cycle
        c = _CAND.get(tok)
        if not c or c.get("paired") or not c.get("await_px"):
            return None
        lp = _f(live_px)
        ep = _f(c.get("entry_px"))
        age = now - float(c.get("ts") or 0)
        # validasi umur ulang di sini (anti race dgn _maybe_pair)
        if not (PAIR_MIN_AGE_S <= age <= PAIR_MAX_AGE_S):
            return None
        if not lp or lp <= 0 or not ep or ep <= 0:
            return None
        fwd = (lp / ep - 1) * 100 - COST_PCT
        row = {"ts": round(now, 1),
               "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
               "event": "pair", "token16": str(token16),
               "symbol": str(c.get("symbol") or ""),
               "regime": str(c.get("regime") or ""),
               "age_h": round((now - float(c["ts"])) / 3600, 1),
               "entry_px": ep, "live_px": lp,
               "fwd_ret_pct": round(fwd, 2),
               "se_score": c.get("score"), "has_signal": c.get("signal")}
        c["paired"] = True
        _save_cand()
        _write(row)
        return row
    except Exception:
        return None


def note_entry_price(token16: str, price, symbol: str = "",
                     ts: float | None = None) -> None:
    """Simpan harga kandidat saat dicatat (dipakai utk fwd_ret)."""
    try:
        c = _CAND.get(str(token16).lower())  # [K209b] kunci lowercase konsisten
        if c is not None:
            c["entry_px"] = _f(price)
            c["symbol"] = str(symbol or c.get("symbol") or "")
            if ts is not None:
                c["ts"] = float(ts)
            _save_cand()
    except Exception:
        pass


def _write(row: dict) -> None:
    try:
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=True) + "\n")
    except Exception:
        pass
