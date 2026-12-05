# -*- coding: utf-8 -*-
"""seller_exhaustion_flow_gt.py — K217 (02/12): sumber flow ALTERNATIF utk SOL.

Latar: feed smartmoney (K28) di SOL sering cuma menangkap SATU sisi transaksi
per token per window (sell=0 atau buy=0) → bs_ratio None 77% → syarat
buyers-dominance mustahil dievaluasi → sinyal penuh 0/125. Bukti: funnel
flow-fresh→bs-terisi SOL 23% vs RH 48%.

Sumber alternatif: GT /pools/<pool>/trades (infra K155 sudah ada, pacing aman)
→ agregat buy/sell USD + wallet unik per window 1 jam, DUA sisi selalu terisi
(tape on-chain lengkap). Modul ini TIDAK mengganti feed K28 — menyusun rec
parallel dgn key berbeda, dipakai shadow banding (log-only), vonis terpisah.

Log: event "flow_gt" + "cand_gt" ke regime_seller_exhaustion_gt.jsonl (file
terpisah — jangan campur kohort). Semua angka sama semantiknya dgn K208.
Fail-open total. Rollback: hapus cron call, file mati sendiri.

[K230 04/12] Sizing conviction shadow (prereg
docs/preregister_k230_sizing_conviction_0412.md): event "size_ref" + "pair"
ke regime_sizing_conviction.jsonl (file KETIGA — kohort sendiri, GT jsonl
tetap stabil utk vonis K218/K227). Multiplier ×1,5 stage-B (bs>=1.3 &
vr>=1.5, angka beku prereg K218) / ×0,5 whale_net_sell (definisi K227) /
×1,0 netral — whale menang kalau bentrok (defensif). Log-only, nol efek
executor. Rollback: env SIZING_CONVICTION_SHADOW=0 + restart (1 flag).
Catatan: `matched` (BUY engine) tidak diketahui saat cand → diisi None dan
dijoin offline dari journal saat evaluasi (nol sentuhan engine.py).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GT_FLOW_PATH = ROOT / "logs" / "k208_gt_flow_history.json"
GT_JSONL = ROOT / "logs" / "regime_seller_exhaustion_gt.jsonl"

FLOW_TTL_S = 48 * 3600.0
WINDOW_S = 3600.0            # window agregasi 1 jam (selaras hourly engine)
COST_PCT = 0.9
PAIR_MIN_AGE_S = 20 * 3600.0
PAIR_MAX_AGE_S = 72 * 3600.0
WHALE_SELL_USD = 500.0       # [K227] whale = total sell >= ini dlm window 1j

# [K230] sizing conviction shadow — angka beku prereg K218/K227, bukan tuning
CONV_JSONL = ROOT / "logs" / "regime_sizing_conviction.jsonl"
CONV_STAGE_B_BS = 1.3        # prereg K218 stage-B: bs_1m >= 1.3 (proksi bs_1h)
CONV_STAGE_B_VR = 1.5        # prereg K218 stage-B: vol_ratio >= 1.5
CONV_UP = 1.5                # stage-B terpenuhi
CONV_DOWN = 0.5              # whale_net_sell (menang kalau bentrok — defensif)

# [K231] barrier probability shadow — angka beku config live (B: mom_tp/mom_sl)
BAR_JSONL = ROOT / "logs" / "regime_barrier_gt.jsonl"
BAR_TP_PCT = 30.0            # mom_tp_pct (config K-live B_MOMENTUM)
BAR_SL_PCT = -15.0           # mom_sl_pct
BAR_SAVE_DELTA_PP = 0.5      # tulis disk bila ekstrem gerak >= 0,5pp
BAR_SCAN_EVERY_S = 300.0     # scan expired throttle

# bobot & syarat SAMA dgn K208 (bs 30, dsel 20, dhold 10, vr 10, liq 10,
# cvd 10, absorb 5, dbuy 5) — utk comparability. Signal: bs>=1.5 & d_sel<=0
# & cvd>0 (identik).
SIGNAL_BS = 1.5

_GT_FLOW: dict = {}          # tok16 -> rec (sama semantik dgn _FLOW K208)
_last_write = 0.0


def _f(x):
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def _load():
    try:
        if GT_FLOW_PATH.exists():
            d = json.loads(GT_FLOW_PATH.read_text(encoding="utf-8")) or {}
            now = time.time()
            for k, v in d.items():
                # [K217] key "|_events" berisi LIST (raw window gulir) — muat
                # apa adanya; rec dict divalidasi umur seperti biasa.
                if isinstance(v, list):
                    _GT_FLOW[k] = v
                elif isinstance(v, dict) and now - float(v.get("ts") or 0) < FLOW_TTL_S:
                    _GT_FLOW[k] = v
    except Exception:
        pass


def _save():
    global _last_write
    try:
        now = time.time()
        if now - _last_write < 60:      # throttle 1x/menit
            return
        _last_write = now
        fresh = {}
        for k, v in _GT_FLOW.items():
            if k.endswith("|_events"):
                # [K217] raw window gulir: list event — simpan apa adanya
                fresh[k] = v
            elif now - float(v.get("ts") or 0) < FLOW_TTL_S:
                fresh[k] = v
        tmp = GT_FLOW_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(fresh), encoding="utf-8")
        import os
        os.replace(tmp, GT_FLOW_PATH)
    except Exception:
        pass


_load()


def observe_gt_trades(full_addr: str, symbol: str = "", now: float | None = None,
                      price: float | None = None) -> dict | None:
    """Agregat tape GT (dari _fetch_gt_volratio-level data) → rec flow GT.

    trades = list atribut GT /trades (block_timestamp, kind, volume_in_usd,
    tx_from/to wallet). Dipanggil dgn hasil fetch K155 (reuse payload — nol
    call ekstra saat dipanggil dari sweep; call mandiri utk cron cadangan).
    Return rec flow atau None.
    """
    raise NotImplementedError("dipakai via feed_trades()")


def feed_trades(tok16: str, trades: list, symbol: str = "",
                 now: float | None = None, price: float | None = None) -> dict | None:
    """ trades = list dict GT: {ts_epoch, kind buy|sell, volume_usd, wallet}.
    Agregasi window 1 jam → rec + delta sellers/buyers antar window (2-titik,
    sama dgn K208). Write jsonl event flow_gt. Fail-open."""
    global _last_write
    try:
        now = float(now if now is not None else time.time())
        tok = str(tok16).lower()
        buy = sell = 0.0
        sellers, buyers = set(), set()
        buy_sell_events = []      # [K217] raw utk window gulir 1j
        for t in trades or []:
            try:
                ts = _f((t or {}).get("ts_epoch"))
                if ts is None or now - ts > WINDOW_S:
                    continue
                amt = _f((t or {}).get("volume_usd")) or 0.0
                kind = (t or {}).get("kind")
                w = (t or {}).get("wallet")
                if kind == "buy":
                    buy += amt
                    if w:
                        buyers.add(w)
                    buy_sell_events.append({"ts": ts, "buy": amt, "sell": 0.0})
                else:
                    sell += amt
                    if w:
                        sellers.add(w)
                    # [K227] wallet disertakan utk agregasi whale per wallet
                    buy_sell_events.append({"ts": ts, "buy": 0.0, "sell": amt,
                                            "w": w})
            except Exception:
                continue
        prev = _GT_FLOW.get(tok) or {}
        prevprev = _GT_FLOW.get(tok + "|prev") or {}
        d_sellers = (int(prev.get("n_sellers") or 0) - int(prevprev.get("n_sellers") or 0)
                     if (prev and prevprev) else None)
        d_buyers = (int(prev.get("n_buyers") or 0) - int(prevprev.get("n_buyers") or 0)
                    if (prev and prevprev) else None)
        if prev:
            _GT_FLOW[tok + "|prev"] = prev
            # [K217-fix] rec BARU harus di-set SEBELUM dipindah ke |prev —
            # kalau tidak, n_sellers/n_buyers window ini tertinggal di rec
            # lama saat dipindah (delta cycle-3 yang benar). Urutan: prev→
            # |prev dulu (snapshot lama), lalu rec baru ditimpa di bawah.
        cvd = round(buy - sell, 2)
        _prev_cvd = _f(prev.get("cvd"))
        # [K217 02/12] BS WINDOW GULIR: bs dari cycle snapshot saja mengulang
        # penyakit K28 di SOL (cycle sering satu sisi → bs None). Di sini rec
        # menyimpan raw window 1j TERAKHIR yang digulir (buang event >1j saat
        # feed berikutnya) — bs dihitung dari buy_1h/sell_1h: dua sisi hampir
        # selalu ada utk token aktif. CVD & delta wallet tetap per-cycle
        # (semantik K208 dipertahankan utk comparability).
        # [K217-fix] events lama diambil dari key TERPISAH (bukan dari prev —
        # rec dict tidak menyimpan list). _events di-set feed sebelumnya.
        prev_events = _GT_FLOW.get(tok + "|_events") or []
        kept = [e for e in prev_events if now - float(e.get("ts") or 0) <= WINDOW_S]
        kept.extend(buy_sell_events)  # diisi loop di atas (di bawah rec init)
        b1 = sum(e["buy"] for e in kept)
        s1 = sum(e["sell"] for e in kept)
        bs_1h = round(b1 / s1, 3) if (b1 and s1 and s1 > 0) else None
        # [K227 04/12] WHALE NET-SELL (shadow, log-only) — dari raw events
        # window 1j yang sama (nol call API baru). Whale = wallet dgn total
        # SELL >= $500 dalam window (absolut USD, bukan percentile — lihat
        # docs/K227_whale_netsell_shadow.md prereg). Threshold sensitivitas
        # 250/1000 dilaporkan saat evaluasi, keputusan tetap 500.
        whale_sell = 0.0
        whale_by_w = {}
        for e in kept:
            w = e.get("w")
            es = e.get("sell") or 0.0
            if w and es > 0:
                whale_by_w[w] = whale_by_w.get(w, 0.0) + es
        for w, tot in whale_by_w.items():
            if tot >= WHALE_SELL_USD:
                whale_sell += tot
        n_whale = sum(1 for t in whale_by_w.values() if t >= WHALE_SELL_USD)
        whale_share = round(whale_sell / s1, 3) if (s1 and s1 > 0) else None
        whale_net_sell = bool(whale_share is not None and whale_share >= 0.5
                              and n_whale >= 1)
        rec = {"ts": round(now, 1), "buy": round(buy, 2), "sell": round(sell, 2),
               "buy_1h": round(b1, 2), "sell_1h": round(s1, 2), "bs_1h": bs_1h,
               "whale_sell_usd": round(whale_sell, 2),
               "n_whale_sellers": n_whale,
               "whale_sell_share": whale_share,
               "whale_net_sell": whale_net_sell,
               "n_sellers": len(sellers), "n_buyers": len(buyers),
               "d_sellers": d_sellers, "d_buyers": d_buyers, "cvd": cvd,
               "cvd_flip": bool(_prev_cvd is not None and _prev_cvd < 0 and cvd >= 0),
               "symbol": str(symbol or prev.get("symbol") or "")}
        if price:
            rec["px"] = _f(price)
        # [K217-fix2 02/12] PRESERVE flag kandidat: mark_candidate menyimpan
        # cand_ts/cand_px/cand-flag di rec flow — feed cycle berikutnya JANGAN
        # menimpanya (persis penyakit K209c: kandidat hilang → pair mustahil).
        for _k in ("cand_ts", "cand_px", "score", "has_signal", "paired"):
            if _k in prev:
                rec[_k] = prev[_k]
        _GT_FLOW[tok] = rec
        # [K217] simpan raw event utk window gulir — key terpisah agar _save()
        # (yang skip key ber "|") tidak membuangnya... PENGECEKAN: _save() di
        # modul ini menyimpan SEMUA dict dgn "ts" — key "|_events" adalah list,
        # tidak punya "ts" → aman ikut tersimpan JSON (list). Reload juga aman
        # (isinstance dict check → list di-skip → events hilang saat restart,
        # itu OK: window gulir rebuild sendiri dalam 1 cycle).
        _GT_FLOW[tok + "|_events"] = kept
        _save()
        row = {"ts": round(now, 1),
               "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
               "event": "flow_gt", "token16": tok, "symbol": rec["symbol"],
               "buy_usd": rec["buy"], "sell_usd": rec["sell"],
               "n_sellers": rec["n_sellers"], "n_buyers": rec["n_buyers"],
               "d_sellers": d_sellers, "d_buyers": d_buyers, "cvd": cvd,
               "cvd_flip": rec["cvd_flip"], "px": rec.get("px"),
               "whale_sell_usd": rec["whale_sell_usd"],
               "n_whale_sellers": rec["n_whale_sellers"],
               "whale_sell_share": rec["whale_sell_share"],
               "whale_net_sell": rec["whale_net_sell"]}
        # [K229 proxy] perubahan harga antar-cycle — utk kajian fragilitas pool
        _px_now, _px_prev = rec.get("px"), _f(prev.get("px"))
        if _px_now and _px_prev:
            row["px_chg_pct"] = round((_px_now / _px_prev - 1) * 100, 2)
        _write(row)
        return rec
    except Exception:
        return None


def candidate_from_gt(cfg, tok16: str, holders_delta=None, vol_ratio=None,
                      liq_usd=None, mcap_usd=None,
                      live_px=None, px_prev=None,
                      ts: float | None = None) -> dict | None:
    """Snapshot kandidat gaya K208 tapi dari flow GT (shadow banding).
    Skor & syarat identik dgn K208 — hasilnya TIDAK dicampur kohort K208."""
    try:
        now = float(ts if ts is not None else time.time())
        tok = str(tok16).lower()
        prev = _GT_FLOW.get(tok) or {}
        prev_ts = _f(prev.get("ts"))
        fresh = bool(prev_ts and now - prev_ts <= FLOW_TTL_S)
        # [K217] BS UTAMA = window gulir 1j (bs_1h) — dua sisi hampir selalu
        # ada utk token aktif (akar masalah K28-SOL: cycle snapshot satu sisi).
        # bs per-cycle disimpan sbg referensi (komparabilitas), bukan utk signal.
        bs = _f(prev.get("bs_1h"))
        if bs is None:
            b1, s1 = _f(prev.get("buy_1h")), _f(prev.get("sell_1h"))
            bs = round(b1 / s1, 3) if (b1 and s1 and s1 > 0) else None
        d_sel = (_f(prev.get("d_sellers")) if fresh else None)
        cvd = (_f(prev.get("cvd")) if fresh else None)
        d_buy = (_f(prev.get("d_buyers")) if fresh else None)
        # absorption proxy sederhana (sell besar + harga diam)
        # [K217-fix] variabel bs_1h menggantikan per-cycle buy/sell (yang tak
        # lagi didefinisikan) — absorption dari sell_1h.
        absorb = False
        _pp = _f(px_prev) or _f(prev.get("px"))
        _sell_1h = _f(prev.get("sell_1h"))
        if fresh and _sell_1h is not None and _sell_1h >= 2_000.0 and _f(live_px) and _pp:
            try:
                absorb = abs(_f(live_px) / _pp - 1) * 100 <= 1.0
            except Exception:
                absorb = False
        sig = bool(bs is not None and bs >= SIGNAL_BS and d_sel is not None
                   and d_sel <= 0 and (cvd is not None and cvd > 0))
        row = {"ts": round(now, 1),
               "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
               "event": "cand_gt", "token16": tok,
               "symbol": str(prev.get("symbol") or ""),
               "flow_fresh": fresh, "bs_ratio": bs,
               "delta_sellers": d_sel, "cvd": cvd, "delta_buyers": d_buy,
               "absorb": absorb, "holders_delta": _f(holders_delta),
               "vol_ratio": _f(vol_ratio), "liq_usd": _f(liq_usd),
               "mcap_usd": _f(mcap_usd),
               "whale_net_sell": prev.get("whale_net_sell"),
               "whale_sell_share": prev.get("whale_sell_share"),
               "has_signal": sig}
        _write(row)
        _conv_size_ref(row)          # [K230] sizing conviction shadow
        return row
    except Exception:
        return None


def pair_gt(tok16: str, live_px, ts: float | None = None) -> dict | None:
    """Pairing forward 20-72j kandidat GT (entry_px dari rec px)."""
    try:
        now = float(ts if ts is not None else time.time())
        tok = str(tok16).lower()
        # [K231] barrier MFE/MAE + finalisasi — SEBELUM early-return pairing,
        # karena window barrier = 0..72j utk semua kandidat (pairing cuma
        # metadata). Fail-open sendiri.
        barrier_track(tok16, live_px, now)
        prev = _GT_FLOW.get(tok) or {}
        prevprev = _GT_FLOW.get(tok + "|prev") or {}
        if not prev or prev.get("paired"):
            return None
        age = now - float(prev.get("cand_ts") or 0)
        if not (PAIR_MIN_AGE_S <= age <= PAIR_MAX_AGE_S):
            return None
        ep = _f(prev.get("cand_px"))
        lp = _f(live_px)
        if not lp or lp <= 0 or not ep or ep <= 0:
            return None
        fwd = (lp / ep - 1) * 100 - COST_PCT
        row = {"ts": round(now, 1),
               "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
               "event": "pair_gt", "token16": tok,
               "symbol": str(prev.get("symbol") or ""),
               "age_h": round(age / 3600, 1),
               "entry_px": ep, "live_px": lp,
               "fwd_ret_pct": round(fwd, 2),
               "se_score": prev.get("score"), "has_signal": prev.get("has_signal"),
               "whale_net_sell": prev.get("whale_net_sell"),
               "whale_sell_share": prev.get("whale_sell_share"),
               "source": "gt"}
        prev["paired"] = True
        _save()
        _write(row)
        _conv_pair(row)              # [K230] sizing conviction shadow
        return row
    except Exception:
        return None


def mark_candidate(tok16: str, price, symbol: str = "", score=None,
                   has_signal: bool = False, ts: float | None = None) -> None:
    try:
        tok = str(tok16).lower()
        rec = _GT_FLOW.get(tok) or {}
        rec["cand_ts"] = float(ts if ts is not None else time.time())
        rec["cand_px"] = _f(price)
        rec["symbol"] = str(symbol or rec.get("symbol") or "")
        rec["score"] = score
        rec["has_signal"] = bool(has_signal)
        rec["paired"] = False
        _GT_FLOW[tok] = rec
        _save()
    except Exception:
        pass


# ---------------------------------------------------------------- [K231] ---
# BARRIER PROBABILITY SHADOW — P(TP +30% dulu sebelum SL −15%) dari kandidat
# GT. Log-only, fail-open, 1 flag rollback (BARRIER_SHADOW=0). Angka TP/SL
# dibekukan dari config live (mom_tp_pct/mom_sl_pct), BUKAN tuning.
# MFE/MAE di-track per kandidat belum-paired; path difinalisasi di usia
# ≥ PAIR_MAX_AGE_S (window seragam). Ambigu (TP & SL tersentuh) = KALAH
# (konservatif — urutan tick tak diketahui dari ekstrem).

def _bar_enabled() -> bool:
    try:
        return str(os.environ.get("BARRIER_SHADOW", "1")).strip() != "0"
    except Exception:
        return True


def _bar_write(row: dict) -> None:
    try:
        with open(BAR_JSONL, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=True) + "\n")
    except Exception:
        pass


_last_bar_scan = 0.0


def barrier_track(tok16: str, live_px, now: float | None = None) -> None:
    """[K231] Update MFE/MAE kandidat belum-paired + finalisasi path usia ≥72j.

    Dipanggil dari pair_gt() dgn harga live tiap cycle per token (call-site
    engine K217 SUDAH ADA — nol sentuhan engine.py). Finalisasi expired
    kandidat yang hilang dari universe dijalankan oportunistik (throttle
    5 mnt) dari sini — anti survivorship-bias: path 'expired' tetap masuk
    tabel sebagai non-menang.
    """
    global _last_bar_scan
    try:
        if not _bar_enabled():
            return
        now = float(now if now is not None else time.time())
        tok = str(tok16).lower()
        rec = _GT_FLOW.get(tok)
        # [K231] track jalan utk SEMUA kandidat belum bar_done, 0..72j penuh —
        # `paired` (umur 20-72j) cuma metadata, BUKAN akhir window barrier.
        if rec is not None and not rec.get("bar_done") and rec.get("cand_ts"):
            cand_ts = float(rec.get("cand_ts") or 0)
            cand_px = _f(rec.get("cand_px"))
            lp = _f(live_px)
            if cand_px and lp and lp > 0 and cand_ts > 0:
                age_s = now - cand_ts
                if age_s <= PAIR_MAX_AGE_S:
                    x = (lp / cand_px - 1.0) * 100.0
                    prev_mfe = _f(rec.get("bar_mfe_pct"))
                    prev_mae = _f(rec.get("bar_mae_pct"))
                    # None-check eksplisit — fallback `or` memusnahkan 0.0
                    mfe = x if prev_mfe is None else max(prev_mfe, x)
                    mae = x if prev_mae is None else min(prev_mae, x)
                    d_pp = max((abs(mfe - prev_mfe)
                                if prev_mfe is not None else 0.0),
                               (abs(mae - prev_mae)
                                if prev_mae is not None else 0.0))
                    if (prev_mfe is None or prev_mae is None
                            or d_pp >= BAR_SAVE_DELTA_PP):
                        rec["bar_mfe_pct"] = round(mfe, 3)
                        rec["bar_mae_pct"] = round(mae, 3)
                        rec["bar_last_ts"] = round(now, 1)
                        _save()
        # finalisasi: (a) kandidat ini, (b) scan oportunistik 5 mnt
        _bar_maybe_finalize(tok, now)
        if now - _last_bar_scan >= BAR_SCAN_EVERY_S:
            _last_bar_scan = now
            for k, v in list(_GT_FLOW.items()):
                if k.endswith("|_events") or k.endswith("|prev"):
                    continue
                if isinstance(v, dict) and v.get("cand_ts") and not v.get("bar_done"):
                    try:
                        _bar_finalize(str(k), v, now)
                    except Exception:
                        pass
    except Exception:
        pass


def _bar_maybe_finalize(tok: str, now: float) -> None:
    try:
        rec = _GT_FLOW.get(tok)
        if isinstance(rec, dict) and rec.get("cand_ts") and not rec.get("bar_done"):
            _bar_finalize(tok, rec, now)
    except Exception:
        pass


def _bar_finalize(tok: str, rec: dict, now: float) -> None:
    """Finalisasi path barrier usia ≥ PAIR_MAX_AGE_S → event `barrier` jsonl."""
    try:
        cand_ts = float(rec.get("cand_ts") or 0)
        if not cand_ts or rec.get("bar_done"):
            return
        if now - cand_ts < PAIR_MAX_AGE_S:
            return
        mfe = _f(rec.get("bar_mfe_pct"))
        mae = _f(rec.get("bar_mae_pct"))
        hit_tp = bool(mfe is not None and mfe >= BAR_TP_PCT)
        hit_sl = bool(mae is not None and mae <= BAR_SL_PCT)
        win = hit_tp and not hit_sl          # ambigu = kalah (prereg K231)
        _bar_write({
            "event": "barrier", "ts": round(now, 1),
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(now)),
            "token16": tok, "symbol": str(rec.get("symbol") or ""),
            "cand_ts": round(cand_ts, 1),
            "outcome": ("win" if win else
                        ("ambig" if (hit_tp and hit_sl) else "loss")),
            "hit_tp": hit_tp, "hit_sl": hit_sl,
            "mfe_pct": mfe, "mae_pct": mae,
            "bar_tp_pct": BAR_TP_PCT, "bar_sl_pct": BAR_SL_PCT,
            "score": rec.get("score"), "has_signal": rec.get("has_signal"),
            "whale_net_sell": rec.get("whale_net_sell"),
            "final": ("paired" if rec.get("paired") else "expired"),
            "source": "gt"})
        rec["bar_done"] = True
        _save()
    except Exception:
        pass


def _conv_write(row: dict) -> None:
    """[K230] writer file ketiga — fail-open, tak pernah raise."""
    try:
        with open(CONV_JSONL, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=True) + "\n")
    except Exception:
        pass


def _conv_enabled() -> bool:
    """[K230] 1 flag rollback: SIZING_CONVICTION_SHADOW=0 → mati."""
    try:
        return str(os.environ.get("SIZING_CONVICTION_SHADOW", "1")).strip() != "0"
    except Exception:
        return True


def _conv_multiplier(bs_ratio, vol_ratio, whale_net_sell) -> float:
    """[K230] beku prereg: stage-B → ×1,5; whale_net_sell → ×0,5 (menang bila
    bentrok, defensif); selain itu ×1,0."""
    try:
        if bool(whale_net_sell):
            return CONV_DOWN
        bs, vr = _f(bs_ratio), _f(vol_ratio)
        if bs is not None and vr is not None \
                and bs >= CONV_STAGE_B_BS and vr >= CONV_STAGE_B_VR:
            return CONV_UP
        return 1.0
    except Exception:
        return 1.0


def _conv_size_ref(cand_row: dict) -> None:
    """[K230] event size_ref: would-size = tier(mcap) × multiplier.
    Baseline pembanding = tier × 1,0. matched=BUY engine diisi None di sini
    (tak diketahui saat cand) — dijoin offline dari journal saat evaluasi."""
    try:
        if not _conv_enabled():
            return
        tier = None
        try:
            from .money import sizing_tier
            from . import config as _cfgmod
            tier = sizing_tier(_cfgmod.RegimeConfig(), cand_row.get("mcap_usd"))
        except Exception:
            tier = None
        tier_usd = float(tier[0]) if tier else None
        mult = _conv_multiplier(cand_row.get("bs_ratio"),
                                cand_row.get("vol_ratio"),
                                cand_row.get("whale_net_sell"))
        _conv_write({
            "event": "size_ref",
            "ts": cand_row.get("ts"), "iso": cand_row.get("iso"),
            "token16": cand_row.get("token16"),
            "symbol": cand_row.get("symbol"),
            "mcap_usd": cand_row.get("mcap_usd"),
            "tier_usd": tier_usd,
            "bs_ratio": cand_row.get("bs_ratio"),
            "vol_ratio": cand_row.get("vol_ratio"),
            "whale_net_sell": cand_row.get("whale_net_sell"),
            "multiplier": mult,
            "would_size_usd": (round(tier_usd * mult, 2)
                               if tier_usd is not None else None),
            "matched": None})
    except Exception:
        pass


def _conv_pair(pair_row: dict) -> None:
    """[K230] event pair: join fwd_ret NET ke size_ref terakhir token sama.
    delta$ = tier × fwd% × (mult-1); baseline$ = tier × fwd% (tier × 1,0).
    Satu pair ↔ satu size_ref (paired-flag mencegah dobel)."""
    try:
        if not _conv_enabled():
            return
        tok = str(pair_row.get("token16") or "")
        if not tok:
            return
        ref = None
        try:
            with open(CONV_JSONL, "r", encoding="utf-8") as f:
                for line in f:
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    if d.get("event") == "size_ref" \
                            and str(d.get("token16") or "") == tok \
                            and d.get("paired_ts") is None:
                        ref = d
        except Exception:
            return
        if ref is None:
            return
        tier = _f(ref.get("tier_usd"))
        fwd = _f(pair_row.get("fwd_ret_pct"))
        mult = _f(ref.get("multiplier")) or 1.0
        base = (round(tier * fwd / 100.0, 4) if (tier is not None and fwd is not None) else None)
        delta = (round(base * (mult - 1.0), 4) if (base is not None) else None)
        _conv_write({
            "event": "pair", "ts": pair_row.get("ts"),
            "iso": pair_row.get("iso"), "token16": tok,
            "symbol": pair_row.get("symbol"),
            "age_h": pair_row.get("age_h"),
            "fwd_ret_pct": fwd, "multiplier": mult,
            "tier_usd": tier, "baseline_usd": base, "delta_usd": delta,
            "has_signal": pair_row.get("has_signal"),
            "source": "gt"})
        ref["paired_ts"] = pair_row.get("ts")
    except Exception:
        pass


def _write(row: dict) -> None:
    try:
        with open(GT_JSONL, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=True) + "\n")
    except Exception:
        pass


def flow_stats() -> dict:
    """Diagnostik cepat: coverage dua sisi (yang jadi akar masalah K28 di SOL)."""
    n = len([k for k in _GT_FLOW if not k.endswith("|prev") and not k.endswith("|_events")])
    both = sum(1 for k, v in _GT_FLOW.items()
               if not k.endswith("|prev") and not k.endswith("|_events")
               and isinstance(v, dict)
               and _f(v.get("buy")) and _f(v.get("sell"))
               and _f(v.get("sell")) > 0 and _f(v.get("buy")) > 0)
    return {"recs": n, "both_sides": both}
