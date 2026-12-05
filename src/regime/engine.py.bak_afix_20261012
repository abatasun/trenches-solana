"""Regime engine v2 — SATU loop: fetch → update TokenState → classify →
strategy.on_bar → journal → Telegram. Semua regime, semua token, satu journal."""
from __future__ import annotations

import json
import os
import csv
import time
import urllib.request
from pathlib import Path

from .base import Event
from .classifier import classify
from .config import RegimeConfig
from .state import TokenState, load_token_state, save_token_state, trim_bars, STATE_DIR
from .strategies_v2 import EarlyStrategy, PostPumpStrategy
from .strategies_bd import MomentumStrategy, MigratedStrategy

ROOT = Path(__file__).resolve().parent.parent.parent
JOURNAL = ROOT / "logs" / "regime_journal.csv"

# ---------- journal ----------
# K6 guard: counter open posisi per token (utk menolak SELL tanpa BUY — phantom).
_OPEN_BY_TOKEN: dict = {}

# [C3 10/10] Kolom ADITIF harga pool on-chain. NOL GATE: dipakai HANYA utk bukti
# (banding harga API vs node). Sampler: src/regime/shadow_onchain.py.
# Urutan WAJIB sama dgn shadow_onchain.COLS.
ONCHAIN_COLS = ("px_onchain", "dev_onchain_pct", "dev_usd_pct", "onchain_kind",
                "onchain_block", "onchain_hash", "onchain_verdict", "onchain_pool")
_JOURNAL_NCOL: dict = {}      # cache {path: panjang header} — jaga baris sejajar
_SHADOW_ONCHAIN = None        # di-set di run_forever; None = fitur mati (fail-safe)


def _atomic_replace(src, dst):
    """Indireksi kecil: migrasi header bisa diuji tanpa menulis file nyata."""
    os.replace(src, dst)


def _journal_ncol(path=None):
    """Jumlah kolom header jurnal saat ini (None bila belum/tak terbaca)."""
    p = str(path) if path is not None else str(JOURNAL)
    if p not in _JOURNAL_NCOL:
        try:
            with open(p, encoding="utf-8", errors="ignore") as _f:
                _JOURNAL_NCOL[p] = len(next(csv.reader([_f.readline().rstrip("\r\n")])))
        except Exception:                                    # noqa: BLE001
            _JOURNAL_NCOL[p] = None
    return _JOURNAL_NCOL[p]


def _journal_align(row, path=None):
    """Potong/tambah panjang baris agar SAMA dgn header file tujuan.

    Jaring aman: kalau migrasi header gagal (mis. disk penuh), tulis tetap jalan
    dan baris tidak pernah 'ragged' (baris ragged = konsumen DictReader keliru).
    """
    n = _journal_ncol(path)
    if not n or len(row) == n:
        return row
    if len(row) < n:
        return list(row) + [""] * (n - len(row))
    return list(row)[:n]


def _journal_append_columns(new_cols, path=None):
    """Tambah kolom di ujung header — ATOMIK (.tmp + os.replace).

    Sebelum C3 migrasi menulis LANGSUNG ke JOURNAL, file yang sama yang dipakai
    engine live (18k+ baris). Crash di tengah = jurnal terpotong. Sekarang gagal
    = file lama UTUH (fail-safe) dan hanya kolom baru yang tak tersedia.
    """
    p = Path(path) if path is not None else JOURNAL
    tmp = Path(str(p) + f".tmp{os.getpid()}")
    try:
        with open(p, encoding="utf-8", errors="ignore") as f:
            rows = list(csv.reader(f))
        if not rows:
            return False
        hdr = rows[0] + list(new_cols)
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(hdr)
            for r in rows[1:]:
                w.writerow(list(r) + [""] * (len(hdr) - len(r)))
        _atomic_replace(str(tmp), str(p))
        _JOURNAL_NCOL.pop(str(p), None)
        return True
    except Exception as e:                                   # noqa: BLE001
        print(f"[JOURNAL] migrasi header GAGAL (file lama UTUH): "
              f"{type(e).__name__}: {str(e)[:70]}")
        try:
            if tmp.exists():
                tmp.unlink()
        except Exception:                                    # noqa: BLE001
            pass
        return False


def _onchain_cols(token):
    """8 nilai kolom on-chain dari sampler shadow; SELALU aman (fail-open)."""
    sh = _SHADOW_ONCHAIN
    if sh is None:
        return [""] * len(ONCHAIN_COLS)
    try:
        vals = sh.cols(str(token)[:16])
    except Exception:                                        # noqa: BLE001
        return [""] * len(ONCHAIN_COLS)
    vals = list(vals or [])
    if len(vals) < len(ONCHAIN_COLS):
        vals += [""] * (len(ONCHAIN_COLS) - len(vals))
    return vals[:len(ONCHAIN_COLS)]


def _c3_sample(token, meta, st, ev=None, cycle=None, max_age_s: float = 600.0):
    """[C3 10/10] Sampel harga pool on-chain utk token ber-posisi / event BUY-SELL.

    BACA-SAJA + fail-open: TIDAK mengubah keputusan apa pun, tidak pernah
    melempar. Dipanggil (a) tepat setelah on_bar (sebelum baris jurnal ditulis
    → kolom on-chain fresh) dan (b) di akhir blok token (jaga verifikasi posisi
    yg tak punya event di siklus ini; dedup via has_fresh).
    """
    sh = _SHADOW_ONCHAIN
    if sh is None:
        return None
    try:
        kind = getattr(ev, "kind", None)
        has_pos = bool(getattr(st, "strategy_pos", None)
                       or getattr(st, "shadow_pos", None))
        if not (has_pos or kind in ("BUY", "SELL")):
            return None
        t16 = str(token)[:16]
        if ev is None and hasattr(sh, "has_fresh") and sh.has_fresh(t16, max_age_s):
            return None                       # sudah disampel siklus ini
        pool = getattr(st, "pool_address", None)
        if not pool:
            return None
        px = getattr(st, "_live_px", None)
        bars = getattr(st, "bars_4h", None) or []
        return sh.sample_now(token, symbol=(meta or {}).get("symbol"), pool=pool,
                             px_api=(px if px else (bars[-1][4] if bars else None)),
                             px_src=("live_px" if px else "bar4h"),
                             ev_kind=kind, cycle=cycle)
    except Exception as e:                                   # noqa: BLE001
        print(f"[C3] sampel gagal (non-fatal): {type(e).__name__}: {str(e)[:70]}")
        return None


def _journal_init():
    global _OPEN_BY_TOKEN
    _JOURNAL_NCOL.clear()
    if JOURNAL.exists():
        with open(JOURNAL, encoding="utf-8", errors="ignore") as f:
            first = f.readline()
        if "holders_delta" not in first:
            import shutil
            shutil.move(str(JOURNAL), str(JOURNAL) + ".old")
        else:
            # Migrasi header BERTAHAP: terapkan SEMUA level yang belum ada dalam
            # SATU init. Dulu rantai elif → satu level per pemanggilan (jurnal bisa
            # "setengah migrasi" selama beberapa tulisan). Deteksi lewat penanda
            # kolom terakhir tiap level; aditif → baris lama hanya di-pad kosong.
            _mig = [(["entry_cost_pct", "exit_cost_pct", "bars_to_mfe", "mfe_pct"],
                     "entry_cost_pct"),
                    (["executor_regime"], "executor_regime"),
                    (["holders_at_exit", "liq_ratio_exit", "vol_ratio_exit"],
                     "holders_at_exit"),
                    (["px_onchain", "dev_onchain_pct", "dev_usd_pct", "onchain_kind",
                      "onchain_block", "onchain_hash", "onchain_verdict"],
                     "onchain_verdict"),                      # [C3 10/10]
                    (["onchain_pool"], "onchain_pool")]        # [C4 10/10] alamat pool UTUH
            for _cols, _marker in _mig:
                try:
                    with open(JOURNAL, encoding="utf-8", errors="ignore") as _f:
                        _present = _marker in _f.readline()
                except Exception:                                # noqa: BLE001
                    _present = True                              # baca gagal → jangan sentuh
                if not _present:
                    _journal_append_columns(list(_cols))
        # bangun counter open posisi dari journal yg ada (guard K6)
        _OPEN_BY_TOKEN = {}
        import csv as _csv2
        for r in _csv2.DictReader(open(JOURNAL, encoding="utf-8", errors="ignore")):
            t = r.get("token", "")
            if r.get("event_kind") == "BUY":
                _OPEN_BY_TOKEN[t] = _OPEN_BY_TOKEN.get(t, 0) + 1
            elif r.get("event_kind") == "SELL":
                _OPEN_BY_TOKEN[t] = _OPEN_BY_TOKEN.get(t, 0) - 1
    if not JOURNAL.exists():
        JOURNAL.parent.mkdir(parents=True, exist_ok=True)
        with open(JOURNAL, "w", newline="", encoding="utf-8") as f:
            import csv
            csv.writer(f).writerow(["ts", "token", "symbol", "regime", "event_kind",
                                    "price", "usd", "outcome_pct", "msg",
                                    "holders_delta", "lower_high_count", "absorb_bars",
                                    "retrace_pct", "vol_ratio", "mcap_usd",
                                    "entry_cost_pct", "exit_cost_pct", "bars_to_mfe", "mfe_pct",
                                    "executor_regime",
                                    "holders_at_exit", "liq_ratio_exit", "vol_ratio_exit",
                                    *ONCHAIN_COLS])


def estimate_cost_pct(usd: float, liquidity_usd: float | None) -> float:
    """Estimasi all-in cost % (kajian @magersih O2 — cost TIDAK universal):
    fee pool ~0.3% + price impact ~ usd/liquidity. ESTIMASI, bukan quote aktual."""
    liq = liquidity_usd or 0
    impact = (usd / liq * 100) if liq > 0 else 0.0
    return 0.3 + impact


def _apply_liq_gate(ev: Event, liquidity_usd: float, min_liq: float,
                    trade_usd: float | None = None,
                    max_impact_pct: float = 5.0) -> Event:
    """K7 fix — liquidity gate: BUY saat liq < min_liquidity_usd ditolak
    (jadi NOTE SKIP, bukan entry). Mencegah zombie pool / token yg mengering
    setelah masuk tracking (kasus 0xd2638a liq $4K). Pure, testable.
    K33: price-impact estimasi (pola trenches.rs) — usd/(2*liq) > cap → tolak
    (entry $1.000 di pool $50K = impact ~10% → self-move)."""
    if ev.kind != "BUY":
        return ev
    if liquidity_usd < min_liq:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: liquidity ${liquidity_usd:,.0f} < gate ${min_liq:,.0f}")
    if trade_usd and liquidity_usd > 0:
        est_impact = trade_usd / (liquidity_usd * 2) * 100
        if est_impact > max_impact_pct:
            return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                         msg=f"SKIP entry: price impact est {est_impact:.1f}% "
                             f"(${trade_usd:,.0f} di pool ${liquidity_usd:,.0f}) "
                             f"> cap {max_impact_pct:.1f}% — K33")
    return ev


# K9 fix — stale-bars gate (kasus 0x714442 01/09: entry saat bars_4h basi 104,6 jam
# karena kline fetch gagal → fallback 'pakai bars lama'; keputusan entry dari
# konteks basi → SL -38,7% dalam 30 menit). Bar 4h + margin 2 jam = 6 jam.
STALE_BAR_S = 6 * 3600.0


def _apply_stale_bar_gate(ev: Event, st, stale_s: float = STALE_BAR_S) -> Event:
    """K9 fix — BUY diblok bila bar 4h terakhir lebih tua dari stale_s
    (data kline tidak sehat → tidak boleh entry baru). SELL/NOTE selalu lolos
    (exit tidak boleh pernah diblok). Tanpa bar sama sekali = blok BUY juga.
    Pure, testable — dipanggil di loop utama sebelum _apply_liq_gate."""
    if ev.kind != "BUY":
        return ev
    bars = getattr(st, "bars_4h", None)
    if not bars:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg="SKIP entry: bars_4h kosong (data tidak tersedia)")
    last_ts = bars[-1][0]
    age = time.time() - last_ts
    if age > stale_s:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: bar 4h stale {age/3600:.1f}j > {stale_s/3600:.0f}j "
                         f"(data kline tidak sehat, kasus 0x714442)")
    return ev


# K9b fix — live-vs-bar deviation gate (kasus 0x714442 23:42: bar fresh <1j
# tapi close bar $0.0191 vs harga live entry $0.0311 = deviasi +63% — kline
# tidak sinkron dgn live; peak "48h" self-referencing dari harga live →
# entry "dekat peak" palsu → SL -38,7% berulang 2x).
LIVE_BAR_DEV_PCT = 15.0


def _apply_live_dev_gate(ev: Event, st, max_dev_pct: float = LIVE_BAR_DEV_PCT) -> Event:
    """K9b — BUY diblok bila harga live menyimpang >max_dev_pct dari close
    bar 4h terakhir (kline tidak sinkron dgn live). Pure, testable."""
    if ev.kind != "BUY":
        return ev
    # K24: ghost token (bukan base/quote pool) — tidak ada harga live valid,
    # tidak boleh entry (harga BUY tidak bisa diverifikasi vs live).
    if getattr(st, "_ghost", False):
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg="SKIP entry: ghost token (bukan base/quote pool, "
                         "harga live tidak valid) — K24")
    # K29: token-as-quote → bars dlm satuan BASE pool (kasus Rabbit: entry
    # "harga WYFI" 30.000x nilai sebenarnya, SL live-check lintas satuan).
    # Entry baru diblok; posisi lama tetap exit-only (unit internal konsisten).
    if getattr(st, "_unit_mismatch", False):
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg="SKIP entry: unit mismatch — token di-track adalah "
                         "QUOTE pool, bars dlm satuan BASE (kasus Rabbit "
                         "@ $17.8 = harga WYFI) — K29")
    bars = getattr(st, "bars_4h", None)
    if not bars:
        return ev  # sudah ditangani stale gate
    last_close = bars[-1][4]
    if not last_close or not ev.price:
        return ev
    dev = abs(ev.price / last_close - 1) * 100
    if dev > max_dev_pct:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: harga live deviasi {dev:.0f}% dari close bar 4h "
                         f"(${ev.price:.6g} vs ${last_close:.6g}) — kline tidak sinkron")
    return ev


# ── K96 (06/10) — harga bar/entry vs harga TOKEN independen ─────────────────
# Bukti: 0x385f4f (06/10) entry $2.779196 = harga QUOTE pool (AMC), token
# sebenarnya $0.017489 → SELL live 2 menit kemudian $0.01741 → jurnal -99,37%
# (-$993,74) PALSU (PnL nyata ≈ -0,5%). K43/K29 tidak menangkap karena bar DAN
# live px sama-sama dari feed pool yang salah (kompak sesama satuan AMC).
# K96 membandingkan harga entry dgn harga token dari SUMBER BEDA (GMGN info,
# di-cache, 0 call tambahan). Rasio di luar band = satuan/feed salah → blok BUY.
K96_BAND_LO = 0.25
K96_BAND_HI = 4.0


def _token_px_ref(token_full: str):
    """Harga token dari sumber independen (GMGN info cache). (px, ts) | (None, 0)."""
    try:
        from trenches.gmgn_enrich import token_price_cached
        return token_price_cached(token_full)
    except Exception:
        return None, 0.0


def _apply_k96_token_px_gate(ev: Event, st, token_full: str | None = None,
                             band: tuple = (K96_BAND_LO, K96_BAND_HI),
                             px_ref: float | None = None) -> Event:
    """K96 — BUY diblok bila harga entry tidak 1 skala dgn harga TOKEN
    independen (GMGN). Fail-open: harga pembanding tidak tersedia → lolos.
    SELL/NOTE selalu lolos. Pure & testable (px_ref bisa di-inject)."""
    if ev.kind != "BUY" or not ev.price or ev.price <= 0:
        return ev
    if px_ref is None:
        if not token_full:
            return ev
        px_ref, _ts = _token_px_ref(token_full)
    if not px_ref or px_ref <= 0:
        return ev  # tidak ada pembanding → fail-open (K96 bukan gate keras)
    r = ev.price / px_ref
    if r > band[1] or r < band[0]:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: K96 harga bar ${ev.price:.6g} ≠ harga token "
                         f"${px_ref:.6g} (rasio {r:.4g}x, band {band[0]}–{band[1]}) — "
                         f"feed pool kemungkinan satuan quote token (kasus 0x385f4f)")
    # Lolos tapi agak jauh (0,7–1,4 dianggap wajar) → catat jejak px_ref di msg
    # supaya audit lanjutan tidak bergantung cache GMGN yg bisa tertimpa.
    if r > 1.4 or r < 0.7:
        ev.msg = (ev.msg + f" [K96 px_ref ${px_ref:.6g} rasio {r:.2f}x]").strip()
    return ev


# ── K97 / [C] 07/10 — gate basis ENTRY dgn pembanding PASAR (DexScreener) ─────
# Lubang yg ditutup: K9/K9b memakai close bar sbg pembanding (FEED YG SAMA →
# buta bila feed-nya sendiri terkontaminasi, kelas K20/K96/MARIO), dan K96
# memakai cache GMGN (independen tapi sering dingin → fail-open senyap).
# K97 membandingkan basis entry dgn harga POOL YG BOT CATAT (st.pool_address)
# di DexScreener — sumber ketiga, kuota terpisah, hampir selalu hidup.
# Default SHADOW: entry tetap jalan; keputusan dicatat ke
# logs/regime_entry_gate.csv + ctx jurnal. Enforce bila cfg.gate_entry_enforce.
GATE_EPX: dict = {}        # (token16, bar_ts) -> (ts_cache, info)
GATE_EPX_LOGGED: set = set()   # (token16, bar_ts) sudah ditulis CSV (1x per bar)
GATE_EPX_TTL = 1800.0


def _apply_entry_basis_gate(ev: Event, st, cfg, token_full: str | None = None,
                            probe=None, log: bool = True) -> Event:
    """K97 — gate basis ENTRY vs harga pasar (pool milik bot). Pure & testable.

    verdict: OK | OK_NO_DATA | STALE_BASIS | POOL_DRIFT | OFF_MARKET
      OK          |dev| <= gate_dev_pct, pool bot cocok
      POOL_DRIFT  pool bot TAK ada di pasar, tapi basis masih cocok pool lain
      STALE_BASIS pool bot cocok, basis menyimpang > gate_dev_pct (kelas K20/K96)
      OFF_MARKET  pool bot tak ada & basis tak cocok pool mana pun
      OK_NO_DATA  probe gagal → FAIL-OPEN (disengaja & dicatat, bukan senyap)
    """
    if ev.kind != "BUY" or not ev.price or ev.price <= 0:
        return ev
    try:
        dev_cfg = float(getattr(cfg, "gate_dev_pct", 5.0) or 5.0)
    except Exception:
        dev_cfg = 5.0

    token16 = (getattr(st, "token", "") or token_full or "")[:16]
    try:
        bar_ts = float((getattr(st, "bars_4h", None) or [[0]])[-1][0] or 0)
    except Exception:
        bar_ts = 0.0

    ck = (token16, bar_ts)
    _c = GATE_EPX.get(ck)
    if _c and (time.time() - _c[0]) < GATE_EPX_TTL:
        info = _c[1]
    else:
        try:
            if probe is not None:
                info = probe() or {}
            else:
                info = _dexscreener_snapshot(
                    getattr(st, "token", "") or token_full or "",
                    pool_hint=getattr(st, "pool_address", None),
                    network=getattr(cfg, "network", "robinhood")) or {}
        except Exception:
            info = {}
        GATE_EPX[ck] = (time.time(), info or {})
        if len(GATE_EPX) > 64:
            for k in sorted(GATE_EPX, key=lambda k: GATE_EPX[k][0])[:-32]:
                GATE_EPX.pop(k, None)

    try:
        mkt = float((info or {}).get("price") or 0)
    except Exception:
        mkt = 0.0
    seen = str((info or {}).get("pair") or "")
    bot_pool = str(getattr(st, "pool_address", "") or "")
    hit = bool(bot_pool and seen and seen.lower() == bot_pool.lower())
    try:
        liq = float((info or {}).get("liq") or 0)
    except Exception:
        liq = 0.0

    dev = None
    if mkt <= 0:
        verdict, note = "OK_NO_DATA", "probe gagal / harga pasar tak tersedia (fail-open)"
    else:
        dev = (float(ev.price) / mkt - 1) * 100
        if abs(dev) <= dev_cfg:
            verdict = "OK" if hit else "POOL_DRIFT"
            note = ("basis %+.2f%% dari pool bot" % dev) if hit else (
                "basis %+.2f%% dari pool terbesar; pool bot '%s' tak ada di pasar"
                % (dev, (bot_pool[:18] or "(kosong)")))
        elif hit:
            verdict = "STALE_BASIS"
            note = "pool bot COCOK tapi basis menyimpang %+.1f%% (kelas K20/K96)" % dev
        else:
            verdict = "OFF_MARKET"
            note = "basis %+.1f%% vs pool terbesar & pool bot tak ditemukan" % dev

    enforce = bool(getattr(cfg, "gate_entry_enforce", False))
    try:
        _ctx = dict(getattr(ev, "ctx", {}) or {})
        _ctx["gate"] = verdict
        _ctx["gate_dev"] = None if dev is None else round(dev, 2)
        ev.ctx = _ctx
    except Exception:
        pass

    if log and ck not in GATE_EPX_LOGGED:
        GATE_EPX_LOGGED.add(ck)
        if len(GATE_EPX_LOGGED) > 256:
            GATE_EPX_LOGGED.clear()
        try:
            from .gate_log import log_gate
            log_gate(st=st, regime=getattr(ev, "regime", ""), verdict=verdict,
                     dev_pct=dev, bar_ts=bar_ts, entry_px=ev.price, mkt_px=mkt,
                     bot_pool=bot_pool, pool_seen=seen, pool_hit=1 if hit else 0,
                     liq_usd=liq, enforced=enforce, note=note)
        except Exception as _e:      # [C 07/10] jangan senyap: bug kwargs pernah tertelan di sini
            print("[gate_log] GAGAL tulis:", type(_e).__name__, str(_e)[:80], flush=True)

    if enforce and verdict in ("STALE_BASIS", "OFF_MARKET"):
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg="SKIP entry: K97 basis %s (%s) — %s" % (
                         verdict, ("%+.1f%%" % dev) if dev is not None else "n/a", note))
    return ev


# ── K81 fix (17/09, keputusan user pra-eval#2) ─────────────────────────────
# Global re-entry cooldown SEMUA regime (bukan hanya D_MIGRATED).
# Bukti backtest journal 17/09: token single-trade (58) = +$3.264;
# token multi-trade (107) = -$3.119. Re-entry = sumber rugi terbesar.
# Top losers: DOGE-1 5x -$1.376, VLR 4x -$1.156, 0x1cdb28 3x -$1.093.
# Cooldown 24 jam pasca-exit APAPUN (profit/minus) pada token yang sama.
REENTRY_COOLDOWN_S = 24 * 3600.0  # 24 jam


def _open_positions_count() -> int:
    """K82 — jumlah posisi paralel = token dengan net BUY > SELL.

    [fix 09/10] Sebelumnya net global (ΣBUY - ΣSELL) → UNDERCOUNT saat satu
    token punya 2 posisi terbuka (mis. BUY=3/SELL=1): hasil 15 vs 16 posisi
    riil (state & hitung per-token). Gate K82 jadi meleset 1 posisi. Kini
    dihitung per token (net > 0).
    """
    try:
        _net: dict[str, int] = {}
        with open(JOURNAL, encoding="utf-8-sig", errors="ignore") as _fj:
            for rj in csv.DictReader(_fj):
                k = rj.get("event_kind")
                if k not in ("BUY", "SELL"):
                    continue
                _t = (rj.get("token") or "").strip().lower()
                if not _t:
                    continue
                _net[_t] = _net.get(_t, 0) + (1 if k == "BUY" else -1)
        return sum(1 for _v in _net.values() if _v > 0)
    except Exception:
        return 0


_K82_DEFAULT_CONFIG = RegimeConfig()  # K82: default sizing params


# ── K84 fix (18/09, keputusan user) ─────────────────────────────────────────
# GMGN security gate SEMUA regime sebelum entry (playbook risk filter
# #3/#5): top-10 holder concentration + bundler rate + honeypot/rug.
# Bukti: 12 posisi rugi total -90..-100% di journal = pola rug klasik
# yang lolos entry gate lama. GMGN security data: via trenches.gmgn.
GMGN_TOP10_MAX = 0.60          # playbook: >0.6 = discard
GMGN_BUNDLER_MAX = 0.30        # bundle buy ratio tinggi = bundled supply
_UNIT_BAND = 50.0              # K92b/K43: band sanity rasio px (live vs entry/bar)


def _k92b_exit_px(entry_px: float, live_px: float, bar_px: float,
                  band: float = 0.0):
    """K92b / K92b2 [09/10] — pilih harga exit yang JUJUR (anti fill phantom).

    Ancor = harga entry posisi. Urutan: live_px → bar_px → tak ada yang layak.
    Kembalikan (px, outcome_pct, tag, detail):
      "live"    → live_px dipakai apa adanya
      "bar"     → live junk, bar dipakai (detail = rasio live/entry)
      "suspect" → live DAN bar junk → outcome DINOLKAN 0% (detail = rasio bar/entry)

    Bukti kasus: 0x385f4f 12:56 — live 236x → guard K92b jatuh ke bar, tapi bar
    juga 236x (unit feed salah) → jurnal +$235.154 phantom. K92b2 menutup ini.
    """
    _b = band or _UNIT_BAND
    _inv = 1.0 / _b

    def _ok(p):
        return bool(p) and p > 0 and _inv <= (p / entry_px) <= _b

    if not entry_px or entry_px <= 0:
        return live_px, 0.0, "suspect", 0.0
    if _ok(live_px):
        return live_px, (live_px / entry_px - 1) * 100, "live", None
    _r_live = live_px / entry_px if live_px else 0.0
    if _ok(bar_px):
        return bar_px, (bar_px / entry_px - 1) * 100, "bar", _r_live
    _r_bar = bar_px / entry_px if bar_px else 0.0
    return entry_px, 0.0, "suspect", _r_bar


def _exit_unit_net(entry_px, ev_px, bar_px, band: float = 0.0):
    """[B2 09/10] Jaring TERAKHIR utk exit yang TIDAK lewat `_k92b_exit_px`.

    K92b2 hanya jalan bila `st._live_px` ada. Jalur exit lain (bar-based / lane
    shadow) menulis ev.price apa adanya → harga junk lolos ke jurnal
    (kasus CREORA: 0,016712 → 0,00000386 = -99,98% di regime_shadow_journal.csv).

    Kembalikan (px, outcome_pct|None, tag, detail):
      "ok"      → px sudah wajar (outcome None = JANGAN diubah oleh pemanggil)
      "bar"     → px junk, bar dipakai (detail = rasio px/entry)
      "suspect" → px DAN bar junk → outcome DINOLKAN 0% (px dikembalikan = entry)
    """
    _b = band or _UNIT_BAND
    _inv = 1.0 / _b
    if not entry_px or entry_px <= 0:
        return ev_px, None, "ok", None
    if ev_px and _inv <= (ev_px / entry_px) <= _b:
        return ev_px, None, "ok", None
    _r_ev = (ev_px / entry_px) if ev_px else 0.0
    if bar_px and _inv <= (bar_px / entry_px) <= _b:
        return bar_px, (bar_px / entry_px - 1) * 100, "bar", _r_ev
    return entry_px, 0.0, "suspect", _r_ev


_GMGN_CACHE: dict = {}         # token16 -> (ts, GmgnSecurity)
_GMGN_CACHE_TTL = 24 * 3600.0  # security data jarang berubah — cache 24j


def _gmgn_security_cached(token_full: str, chain: str = "robinhood"):
    """K84 — GMGN security dgn cache 24j (hemat kuota CLI)."""
    import time as _t
    key = token16_ = token_full[:16]
    rec = _GMGN_CACHE.get(key)
    if rec and (_t.time() - rec[0]) < _GMGN_CACHE_TTL:
        return rec[1]
    try:
        from trenches.gmgn import gmgn_security
        sec = gmgn_security(token_full, chain=chain)
    except Exception:
        return None
    _GMGN_CACHE[key] = (_t.time(), sec)
    return sec


def _apply_gmgn_security_gate(ev: Event, token16: str, token_full: str | None,
                              chain: str = "robinhood") -> Event:
    """K84 — tolak entry bila GMGN security menunjukkan rug-pattern:
    honeypot, rug_ratio tinggi, top10 concentration >60%, bundler >30%.
    GMGN tidak tersedia / data None = gate LEWATI (fail-open, dgn NOTE)."""
    if ev.kind != "BUY" or not token_full:
        return ev
    sec = _gmgn_security_cached(token_full, chain)
    if sec is None:
        return ev
    reasons = []
    if sec.is_honeypot:
        reasons.append("honeypot")
    if sec.rug_ratio is not None and sec.rug_ratio > 0.3:
        reasons.append(f"rug_ratio {sec.rug_ratio:.2f}")
    if sec.top10_holder_rate is not None and sec.top10_holder_rate > GMGN_TOP10_MAX:
        reasons.append(f"top10 {sec.top10_holder_rate*100:.0f}%")
    if sec.bundler_rate is not None and sec.bundler_rate > GMGN_BUNDLER_MAX:
        reasons.append(f"bundler {sec.bundler_rate*100:.0f}%")
    if sec.sell_tax is not None and sec.sell_tax > 0.10:
        reasons.append(f"sell_tax {sec.sell_tax*100:.0f}%")
    if reasons:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: K84 GMGN security gate — {', '.join(reasons)} "
                         f"(playbook risk filter #3/#5)")
    return ev


_K82_DEFAULT_CONFIG = RegimeConfig()  # K82: default sizing params


def _risk_max_open(default: int | None = None) -> int:
    """[09/10] Saklar risk-cap: env RISK_MAX_OPEN (default = config = 30).

    Default TIDAK mengubah perilaku. Set RISK_MAX_OPEN=12 di .env = keputusan
    RISIKO (bukan alpha); aktif setelah restart engine. Guard in-process.
    """
    if default is None:
        default = _K82_DEFAULT_CONFIG.max_open_positions
    _rv = (os.environ.get("RISK_MAX_OPEN") or "").strip()
    if _rv:
        try:
            _rn = int(float(_rv))
            if _rn > 0:
                return _rn
        except Exception:
            pass
    return default


def _apply_max_open_gate(ev: Event, open_count: int,
                         max_open: int | None = None) -> Event:
    """K82 — blok BUY bila posisi paralel >= max_open (config)."""
    if ev.kind != "BUY":
        return ev
    if max_open is None:
        max_open = _K82_DEFAULT_CONFIG.max_open_positions
    if open_count >= max_open:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: max open {open_count}/{max_open} "
                         f"(K82 sizing framework)")
    return ev


def _apply_global_reentry_gate(ev: Event, token16: str,
                               cooldown_s: float = REENTRY_COOLDOWN_S) -> Event:
    """K81 — blok BUY pada token yang baru exit (profit/minus) dalam
    cooldown_s terakhir, SEMUA regime. Pure, testable."""
    if ev.kind != "BUY":
        return ev
    rec = _RECENT_EXITS.get(token16)
    if not rec:
        return ev
    ts_exit, out = rec
    age = time.time() - ts_exit
    if age < cooldown_s:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: K81 global re-entry cooldown {age/3600:.1f}j "
                         f"< {cooldown_s/3600:.0f}j (exit terakhir {out:+.0f}%; "
                         f"multi-trade tokens net -$3.119 backtest)")
    return ev


# ── K11 fix (02/09, keputusan user pasca-evaluasi K8) ──────────────────────
# (i) cooldown re-entry D_MIGRATED: token yg baru exit minus tidak boleh entry
#     lagi selama COOLDOWN_D_S. Bukti: re-entry D round≥2 = 0W/6L avg -17,7%.
# (ii) market-regime filter: entry BARU semua regime di-pause saat dump
#     (global mcap 24h < MARKET_DUMP_PCT). Bukti: 15 loss dump hari-2 vs
#     breakeven hari-1. Nilai market di-fetch per cycle & di-cache.
COOLDOWN_D_S = 12 * 3600.0      # (i) 12 jam
MARKET_DUMP_PCT = -3.0          # (ii) ambang dump 24h
_market_state = {"mcap_24h_pct": None, "fetched_ts": 0.0}


def _record_exit_for_cooldown(token16: str, outcome_pct: float, ts: float | None = None):
    """Catat exit minus utk cooldown re-entry (dipanggil saat SELL dijurnal)."""
    _RECENT_EXITS[token16] = (ts if ts is not None else time.time(), outcome_pct)


_RECENT_EXITS: dict = {}  # token16 -> (ts_exit, outcome_pct)


def _apply_cooldown_d_gate(ev: Event, token16: str,
                           cooldown_s: float = COOLDOWN_D_S) -> Event:
    """K11(i) — re-entry D_MIGRATED diblok bila token sama exit minus (SL/
    trailing/trailing-minus) dalam cooldown_s terakhir. Pure, testable.
    Catatan: hanya regime D — C_POSTPUMP re-entry terbukti profitable (RAM 2x)."""
    if ev.kind != "BUY" or ev.regime != "D_MIGRATED":
        return ev
    rec = _RECENT_EXITS.get(token16)
    if not rec:
        return ev
    ts_exit, out = rec
    if out >= 0:
        return ev  # exit profit → boleh re-entry (PONS round-2 +9,2% bukti)
    age = time.time() - ts_exit
    if age < cooldown_s:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: re-entry D cooldown {age/3600:.1f}j < {cooldown_s/3600:.0f}j "
                         f"(exit terakhir {out:+.0f}%, kasus re-entry D 0W/6L)")
    return ev


# ── K26 fix (03/09, keputusan user pasca A/B cap re-entry D) ────────────────
# Bukti (n=33 D trades): round 1 avg -1.2% (netral), round 2 -9.9% (netral-
# minus), round >=3 = 3W/6L USD -1.383 (SL -20% / trailing-minus beruntun).
# Token yang sudah 2x exit dr D lalu di-entry lagi = chase token 2x gagal.
# A/B counterfactual: cap round<=2 menyelamatkan +$1.383 (realized -2.156 ->
# -773). Round 2 masih punya win besar (0xcde4d3 +396, 0x88fbd9 +266) ->
# cap 2, bukan cap 1.
D_MAX_ENTRIES_PER_TOKEN = 2


def _count_d_entries(token16: str) -> int:
    """K26 — hitung BUY D_MIGRATED lifetime token dari journal."""
    try:
        with open(JOURNAL, encoding="utf-8-sig", errors="ignore") as _fj:
            return sum(1 for rj in csv.DictReader(_fj)
                       if rj.get("token") == token16
                       and rj.get("event_kind") == "BUY"
                       and rj.get("regime") == "D_MIGRATED")
    except Exception:
        return 0


def _apply_c_fomo_gate(ev: Event, holders_delta: float | None,
                        max_fomo_delta: float = 100.0,
                        min_dump_delta: float = -100.0) -> Event:
    """K37+K44 — C_POSTPUMP holders-band gate: Δholders harus ∈ [-100, +100].

    Sisi atas (K37): Δ>+100 = fomo crowd masuk di puncak → beli top.
    Sisi bawah (K44 baru): Δ<-100 = holders tumpah massal → token masih
    jatuh, post-pump belum bottom → jangan tangkap pisau.
    Bukti journal pasca-K6a (n=68): kept Δ∈[-100,100) WR 45% net +$1.949;
    blocked net -$3.360; tanpa gate net -$1.411 (gate membalik C jadi profit).
    Fail-open: data tidak ada → lolos. Pure, testable."""
    if ev.kind != "BUY" or ev.regime != "C_POSTPUMP":
        return ev
    if holders_delta is None:
        return ev  # data tidak ada → fail-open
    if holders_delta > max_fomo_delta:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: fomo holders Δ{holders_delta:+.0f} "
                         f"> {max_fomo_delta:.0f} (beli top fomo) — K37/K44")
    if holders_delta < min_dump_delta:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: holders tumpah Δ{holders_delta:+.0f} "
                         f"< {min_dump_delta:.0f} (belum bottom) — K44")
    return ev


def _apply_c_quality_gate(ev: Event, mcap_usd: float | None,
                           holders_delta: float | None,
                           min_mcap_usd: float = 1_000_000.0) -> Event:
    """K90 — C_POSTPUMP quality gate: mcap ≥ $1M DAN Δholders > 0.

    Backtest honest K90 (docs/backtest_gate_c_2709.md, n=300, feature diukur
    SAAT BUY — tanpa look-ahead): baseline C net -$13.820 PF 0.73 (n=300);
    gate mcap≥$1M+Δholders>0 → net +$26 PF 1.00 WR 45% (n=42, blocked 258).
    Sumber fitur sama dgn journal (st.mcap_usd, holders_history delta 3-titik).
    Fail-open: data tidak ada → lolos (konsisten dgn gaya gate K37/K44).
    Pure, testable."""
    if ev.kind != "BUY" or ev.regime != "C_POSTPUMP":
        return ev
    if mcap_usd is not None and mcap_usd < min_mcap_usd:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: mcap ${mcap_usd/1e6:.2f}M < "
                         f"${min_mcap_usd/1e6:.1f}M (micro post-pump — K90: "
                         f"WR 24% PF 0.55 di kelas ini)")
    if K90_DH_ENABLED and holders_delta is not None and holders_delta <= 0:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: holders Δ{holders_delta:+.0f} ≤ 0 "
                         f"(distribusi pasca-pump — K90)")
    return ev


def _apply_d_entry_cap_gate(ev: Event, token16: str,
                            max_entries: int = D_MAX_ENTRIES_PER_TOKEN) -> Event:
    """K26 — BUY D_MIGRATED diblok bila token sudah >=max_entries entry D
    (round >=3). Pure, testable — dipanggil setelah cooldown gate."""
    if ev.kind != "BUY" or ev.regime != "D_MIGRATED":
        return ev
    n = _count_d_entries(token16)
    if n >= max_entries:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: D entry cap — {n}x entry D sebelumnya "
                         f">= {max_entries} (round >=3 = 3W/6L -$1.383, "
                         f"kasus 0x508ab5/0xcbdfea)")
    return ev


def _fetch_market_state() -> float | None:
    """(ii) global mcap 24h change %. Cache 30 menit (hemat kuota)."""
    now = time.time()
    if now - _market_state["fetched_ts"] < 1800 and _market_state["mcap_24h_pct"] is not None:
        return _market_state["mcap_24h_pct"]
    try:
        d = _gecko_json("https://api.coingecko.com/api/v3/global")
        pct = float(d["data"]["market_cap_change_percentage_24h_usd"])
        _market_state["mcap_24h_pct"] = pct
        _market_state["fetched_ts"] = now
        return pct
    except Exception:
        return _market_state["mcap_24h_pct"]  # gagal → pakai cache terakhir


def _apply_market_gate(ev: Event, mcap_24h_pct: float | None,
                       dump_pct: float = MARKET_DUMP_PCT) -> Event:
    """K11(ii) — BUY diblok saat market dump (global mcap 24h < dump_pct).
    SELL/NOTE selalu lolos. None (data tak tersedia) = lolos (fail-open,
    jangan matikan bot gara2 API). Pure, testable."""
    if ev.kind != "BUY":
        return ev
    if mcap_24h_pct is None:
        return ev
    if mcap_24h_pct < dump_pct:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: market dump (global mcap 24h {mcap_24h_pct:+.1f}% "
                         f"< {dump_pct}%) — entry baru di-pause")
    return ev




# ── K23 fix (03/09, keputusan user pasca-evaluasi B_MOM 22 trade) ──────────
# Bukti: 8/8 entry B dgn vol_ratio < 1.0 = LOSS (-$1.077; momentum tanpa
# konfirmasi volume = momentum palsu). mcap < $2.5M = tulang punggung rugpull
# ($1 x2 -100%, DOGE-1). A/B counterfactual: gate menyelamatkan +$1.208
# (membuang -$1.310 loss, korban +$102 win PONS). Realized: -$1.323 → -$115.
B_MIN_MCAP_USD = 5_000_000.0
B_MIN_VOL_RATIO = 1.0


def _apply_b_quality_gate(ev: Event, mcap_usd: float | None,
                          vol_ratio: float | None) -> Event:
    """K23 — BUY B_MOMENTUM diblok bila mcap mikro ATAU volume menurun.
    Pure, testable — dipanggil di loop utama sebelum _apply_liq_gate."""
    if ev.kind != "BUY" or ev.regime != "B_MOMENTUM":
        return ev
    if mcap_usd is not None and mcap_usd < B_MIN_MCAP_USD:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: B quality — mcap ${mcap_usd/1e6:.1f}M "
                         f"< ${B_MIN_MCAP_USD/1e6:.0f}M (kasus $1 -100% x2)")
    if vol_ratio is not None and vol_ratio < B_MIN_VOL_RATIO:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: B quality — vol_ratio {vol_ratio:.2f} < 1.0 "
                         f"(8/8 loss, kasus 0x714442 -38.7% x2)")
    return ev


# ── K91 fix (28/09) — D_MIGRATED quality gate ─────────────────────────────
# Analisis faktor 66 close D_MIGRATED (01-18/09, paper):
#  (a) vol_ratio terbawah 1/3: WR 27%, avg -8,37% → terbawah-tertil monoton
#      (tengah +1,95%, atas +30,52%). Threshold 1.0 = bawah b1/3 historis
#      (setara K23 B gate; 8/8 loss di B dengan vol<1.0).
#  (b) jam malam (22:00-07:00 WIB): n=26 avg -0,05% vs siang +13,29% —
#      likuiditas tipis, cluster 5 SL 02/09 05:38-07:21.
# Keduanya default ON; set d_quality_gate=false di config utk disable.
D_MIN_VOL_RATIO = 1.0
D_NIGHT_START_H = 22   # WIB
D_NIGHT_END_H = 7      # WIB


# [08/10] K91 DIMATIKAN — ablasi entry-based (tools/gate_ablation.py, 434 trade):
# K91 memblokir 61 dari 82 trade D_MIGRATED yang justru bernilai +$5.615 (PF 1,76),
# menyisakan 21 trade +$496. Komponen vol_ratio<1 memblokir kohort PF 2,12.
# Nyalakan lagi HANYA dengan bukti baru (idealnya shadow-mode dulu).
K91_ENABLED = False
print("[GATE] K91 D-quality %s" % ("AKTIF" if K91_ENABLED else "DIMATIKAN (08/10)"))

# [08/10] Separuh Δholders>0 dari K90 DIMATIKAN (mcap>=$1M TETAP aktif).
# Ablasi lane C (n=321): mcap-only PF 1,26 +$3.849 vs K90-live PF 1,07 +$637; kohort
# dh<=0 (diblokir) PF 1,66 +$3.212, kohort dh>0 (diloloskan) PF 0,89 -> syarat dh tidak
# didukung. Bukti BELUM signifikan (n=27, P(PF<=1)=30%) -> dipantau forward,
# lihat tools/k91_forward.py. Gate fomo (`_apply_c_fomo_gate`) tetap memakai dh.
K90_DH_ENABLED = False
print("[GATE] K90 dh-condition %s" % ("AKTIF" if K90_DH_ENABLED else "DIMATIKAN (08/10)"))


def _apply_d_quality_gate(ev: Event, vol_ratio: float | None) -> Event:
    """K91 — BUY D_MIGRATED diblok bila vol_ratio lemah ATAU jam malam.
    Pure, testable. Exit posisi existing TIDAK terpengaruh (hanya entry)."""
    if not K91_ENABLED:
        return ev
    if ev.kind != "BUY" or ev.regime != "D_MIGRATED":
        return ev
    if vol_ratio is not None and vol_ratio < D_MIN_VOL_RATIO:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: D quality (K91) — vol_ratio {vol_ratio:.2f} "
                         f"< {D_MIN_VOL_RATIO} (terbawah-tertil: WR 27% avg -8,4%)")
    # jam lokal machine = WIB (SE Asia)
    h = time.localtime().tm_hour
    if h >= D_NIGHT_START_H or h < D_NIGHT_END_H:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: D quality (K91) — jam malam {h:02d}:xx "
                         f"(22-07: avg -0,05% vs siang +13,3%)")
    return ev


# ── K92 fix (28/09) — C_POSTPUMP night gate ────────────────────────────────
# Analisis faktor 294 close C_POSTPUMP (exec C): jam malam (22-07 WIB)
# n=135 WR 24% avg -9,47% vs siang n=159 avg -0,12% — pola sama dgn D (K91),
# magnitudo lebih besar. Entry malam = biaya terbesar C setelah mcap mikro
# (sudah ditangani K90 gate mcap>=1M). Hanya entry; exit existing tetap jalan.
def _apply_c_night_gate(ev: Event) -> Event:
    """K92 — BUY C_POSTPUMP diblok jam malam (22:00-07:00 WIB).
    Pure, testable. Exit posisi existing TIDAK terpengaruh (hanya entry)."""
    if ev.kind != "BUY" or ev.regime != "C_POSTPUMP":
        return ev
    h = time.localtime().tm_hour
    if h >= D_NIGHT_START_H or h < D_NIGHT_END_H:
        return Event(kind="NOTE", price=ev.price, regime=ev.regime,
                     msg=f"SKIP entry: C night gate (K92) — jam malam {h:02d}:xx "
                         f"(22-07: n=135 WR 24% avg -9,5% vs siang -0,1%)")
    return ev


# ── K13 fix (02/09) — live-SL monitor ──────────────────────────────────────
# Gap: exit SL bar-based = telat 1-4 jam saat dump cepat (0x714442 -38,7% vs
# SL -15%; VLR pending di bawah SL). Live px per cycle SUDAH tersedia gratis.
# Aturan: posisi terbuka + live px <= SL → exit SEKARANG di harga live.
# Trailing/TP tetap bar-based (scope ketat). Jurnal mencatat harga live asli
# (bukan harga SL palsu) → realized jujur.
def _live_sl_exit(st, strat, live_px: float) -> Event | None:
    """K13/K30b — return SELL event bila harga live menembus SL / TP / trailing.

    K30b (04/09): live-TP & live-trailing menambah live-SL (K13). Trigger sama
    dgn bar-based; hanya WAKTU eksekusi yang dipercepat (0-15 mnt vs 0-4 jam).
    Anti-spike (keputusan user): TP/trail exit perlu konfirmasi 2 pembacaan
    berurutan (cycle ±15 mnt) — spike pool tipis sesaat tidak mengeksekusi.
    SL live-check TIDAK perlu konfirmasi (proteksi rugi = jangan tunda).
    ctx exit_mode="live" → evaluasi Senin bisa memisahkan live vs bar-exit."""
    pos = getattr(strat, "pos", None)
    if pos is None or not live_px:
        return None
    from .base import Event

    def _sell(price, msg):
        outcome = (price / pos.price - 1) * 100 if pos.price else None
        ev = Event(kind="SELL", price=price, usd=0.0, regime=strat.regime,
                   outcome_pct=outcome, msg=msg)
        ev.ctx = {"exit_mode": "live"}
        return ev

    # 1. SL live (K13) — tanpa konfirmasi
    sl = getattr(pos, "sl_px", None)
    if sl and live_px <= sl:
        return _sell(live_px, f"SL live-check: harga live ${live_px:.6g} ≤ SL ${sl:.6g} "
                              f"(bar-based telat, K13)")

    # 2. TP live (K30b) — wajib konfirmasi 2-cycle
    tp = getattr(pos, "tp_px", None)
    if tp and live_px >= tp:
        seen = getattr(st, "_live_tp_confirm", 0)
        try:
            st._live_tp_confirm = 1 if seen < 1 else 0
        except AttributeError:
            st = dict(st)  # stub dict (test lama) → setattr tak bisa; abaikan
        if seen >= 1:  # cycle sebelumnya juga sudah >= TP → konfirmasi
            return _sell(live_px, f"TP live-check (K30b): harga live ${live_px:.6g} "
                                  f"≥ TP ${tp:.6g} (konfirmasi 2 cycle)")
        return None

    # 3. Trailing live (K30b) — wajib konfirmasi 2-cycle
    trail = getattr(pos, "trail_pct", None)
    peak = getattr(pos, "trail_peak", None)
    if trail and peak:
        live_peak = max(peak, live_px)
        pos.trail_peak = live_peak
        trigger = live_peak * (1 - trail)
        if live_px < trigger:
            seen = getattr(st, "_live_trail_confirm", 0)
            try:
                st._live_trail_confirm = 1 if seen < 1 else 0
            except AttributeError:
                pass
            if seen >= 1:
                return _sell(live_px, f"trailing live-check (K30b): ${live_px:.6g} < "
                                      f"peak-live ${live_peak:.6g} −{trail*100:.0f}% "
                                      f"(konfirmasi 2 cycle)")
            return None

    # harga kembali aman → reset konfirmasi
    try:
        st._live_tp_confirm = 0
        st._live_trail_confirm = 0
    except AttributeError:
        pass
    return None


def _journal_write(token: str, symbol: str, regime: str, ev: Event,
                   ctx: dict | None = None, cfg=None):
    """ctx = snapshot kondisi keputusan (utk evaluasi parameter):
    holders_delta, lower_high_count, absorb_bars, retrace_pct, vol_ratio, mcap.
    K6 guard: SELL tanpa BUY terbuka utk token yg sama = DITOLAK (phantom).
    """
    import csv
    _journal_init()
    ctx = ctx or {}
    t = token[:16]
    if (ev.kind == "SELL" and _OPEN_BY_TOKEN.get(t, 0) <= 0
            and not (ev.ctx or {}).get("k85_tracked")):
        print(f"[JOURNAL-GUARD] ⛔ TOLAK SELL tanpa BUY: {symbol} ({t}) — "
              f"phantom/replay, tidak dijurnal. msg={ev.msg[:60]}")
        return
    # K54c: jaminan usd konsisten — SELL dgn outcome tapi usd==0 / tidak cocok
    # capital×outcome (live-SL exit memberi usd=0.0) → hitung ulang dari outcome.
    if ev.kind == "SELL" and ev.outcome_pct is not None and cfg is not None:
        expected = cfg.capital_usd * ev.outcome_pct / 100
        if abs(ev.usd - expected) > 0.5:
            ev.usd = expected
    if ev.kind == "SELL":
        _OPEN_BY_TOKEN[t] = _OPEN_BY_TOKEN.get(t, 0) - 1
    elif ev.kind == "BUY":
        _OPEN_BY_TOKEN[t] = _OPEN_BY_TOKEN.get(t, 0) + 1
    with open(JOURNAL, "a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(_journal_align([
                f"{time.time():.0f}", t, symbol, regime, ev.kind,
                f"{ev.price:.8f}", f"{ev.usd:.2f}",
                f"{ev.outcome_pct:.2f}" if ev.outcome_pct is not None else "",
                ev.msg[:100],
                ctx.get("holders_delta", ""), ctx.get("lower_high_count", ""),
                ctx.get("absorb_bars", ""), ctx.get("retrace_pct", ""),
                ctx.get("vol_ratio", ""), ctx.get("mcap_usd", ""),
                ctx.get("entry_cost_pct", ""), ctx.get("exit_cost_pct", ""),
                ctx.get("bars_to_mfe", ""), ctx.get("mfe_pct", ""),
                ev.regime,
                ctx.get("holders_at_exit", ""), ctx.get("liq_ratio_exit", ""),
                ctx.get("vol_ratio_exit", ""),
                *_onchain_cols(t)]))


# ---------- [A 07/10] LANE SHADOW C ----------
SHADOW_JOURNAL = ROOT / "logs" / "regime_shadow_journal.csv"
_SHADOW_TOKENS: set = set()   # token16 yang punya posisi shadow (lane FAST + routing jurnal)


def _shadow_journal_write(token: str, symbol: str, regime: str, ev: Event,
                          ctx: dict | None = None, cfg=None):
    """[A 07/10] Jurnal TERPISAH utk lane shadow C (skema kolom sama dgn jurnal utama).

    Tujuan: ledger yang DIEKSEKUSI tetap bersih (D/A saja), sementara trade C tetap
    terekam lengkap utk uji falsifikasi (PF shadow >= 1,2 selama 20 trade → C nyala lagi).
    """
    try:
        import csv
        ctx = ctx or {}
        if not SHADOW_JOURNAL.exists():
            SHADOW_JOURNAL.parent.mkdir(parents=True, exist_ok=True)
            try:
                with open(JOURNAL, encoding="utf-8-sig", errors="ignore") as _f:
                    _hdr = _f.readline()
            except Exception:
                _hdr = ""
            with open(SHADOW_JOURNAL, "w", newline="", encoding="utf-8") as _f:
                _f.write(_hdr if _hdr.endswith("\n") else _hdr + "\n")
        # [C3 10/10] jaga skema dua jurnal tetap SAMA (kolom on-chain aditif)
        try:
            with open(SHADOW_JOURNAL, encoding="utf-8-sig", errors="ignore") as _f:
                _sh_first = _f.readline()
            if "onchain_verdict" not in _sh_first:
                _journal_append_columns(list(ONCHAIN_COLS), path=SHADOW_JOURNAL)
        except Exception:                                    # noqa: BLE001
            pass
        if ev.kind == "SELL" and ev.outcome_pct is not None and cfg is not None:
            _exp = cfg.capital_usd * ev.outcome_pct / 100
            if abs(ev.usd - _exp) > 0.5:
                ev.usd = _exp
        with open(SHADOW_JOURNAL, "a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(_journal_align([
                f"{time.time():.0f}", token[:16], symbol, regime, ev.kind,
                f"{ev.price:.8f}", f"{ev.usd:.2f}",
                f"{ev.outcome_pct:.2f}" if ev.outcome_pct is not None else "",
                ("[SHADOW C] " + ev.msg)[:100],
                ctx.get("holders_delta", ""), ctx.get("lower_high_count", ""),
                ctx.get("absorb_bars", ""), ctx.get("retrace_pct", ""),
                ctx.get("vol_ratio", ""), ctx.get("mcap_usd", ""),
                ctx.get("entry_cost_pct", ""), ctx.get("exit_cost_pct", ""),
                ctx.get("bars_to_mfe", ""), ctx.get("mfe_pct", ""),
                ev.regime,
                ctx.get("holders_at_exit", ""), ctx.get("liq_ratio_exit", ""),
                ctx.get("vol_ratio_exit", ""),
                *_onchain_cols(token[:16])]))
    except Exception as _e:
        print("[shadow] GAGAL tulis jurnal:", type(_e).__name__, str(_e)[:60], flush=True)


# ---------- telegram ----------
def _tg_send(text: str) -> None:
    try:
        token = os.environ.get("TELEGRAM_BOT_TOKEN")
        chat = os.environ.get("TELEGRAM_CHAT_ID")
        # kredensial live di eth-usdc-base-bot/.env (lesson fleet), trenches .env fallback
        envs = [ROOT.parent / "eth-usdc-base-bot" / ".env", ROOT / ".env"]
        for env_path in envs:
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
        pass




# ---------- K94 (05/10): watchdog starvasi lane D — nempel di cycle, 0 proses baru ----------
# Root cause 08/09–05/10: `pool_created_ts` tak pernah terisi saat fetch jatuh ke
# fallback DexScreener (Gecko pool API 429 per-IP) → age_s()=None → `migrated` tak
# pernah True → lane D_MIGRATED NOL entry 18 hari TANPA satu pun alarm. Fix K93
# mengisi umur pool dari DexScreener `pairCreatedAt`. K94 = jaring supaya kelas
# kegagalan itu tidak pernah lagi senyap. Desain sengaja:
#   • 0 proses/jadwal baru — menempel di engine yg sudah jalan (keluhan user:
#     watchdog proses terpisah = beban tambahan). Biaya ±1-2 CPU-detik / 6 jam.
#   • ambang & rate-limit bisa di-override → bisa diuji tanpa network (fixtures).
#   • fail-open: error apa pun tidak boleh mengganggu cycle.
K94_MARKER = ROOT / "logs" / "regime_k94_alert.json"
K94_WARMUP_S = 6 * 3600    # jangan menilai sebelum 1 sweep penuh (~4-5 jam) selesai
K94_MIN_CYCLE = 4
K94_REPEAT_S = 24 * 3600   # episode sama: ingatkan maks 1x/hari (anti-spam)
K94_COV_MIN = 0.50         # coverage `pool_created_ts` dianggap sehat
K94_DAYS = 7               # jendela hitung BUY D_MIGRATED


# K94 — diagnosis (05/10): alarm "D nol" saja tidak cukup; alert harus menyebut
# PENYEBABNYA. Semua di bawah read-only & fail-safe (tak boleh ganggu cycle).
K94_STALE_BAR_S = 6 * 3600          # bars 4h lebih tua dari ini = basi (K9)
K94_SKIP_BUCKETS = (
    ("K24 ghost token (bukan base/quote pool)", "ghost token"),
    ("K29 unit mismatch (quote pool)", "unit mismatch"),
    ("K91 D quality (vol_ratio/jam malam)", "D quality (K91)"),
    ("K9 bars 4h basi", "bar 4h stale"),
    ("K9 bars_4h kosong", "bars_4h kosong"),
    ("K9b harga live deviasi", "harga live deviasi"),
    ("D entry cap", "D entry cap"),
    ("market dump", "market dump"),
    ("liquidity/impact", "liquidity $"),
)


def _k94_bars_fresh(d: dict, now: float) -> bool:
    """True bila bar 4h terakhir masih < K94_STALE_BAR_S (kandidat tidak basi)."""
    bars = d.get("bars_4h") or []
    try:
        return bool(bars) and (now - float(bars[-1][0])) <= K94_STALE_BAR_S
    except Exception:
        return False


def _k94_skips(journal: Path, now: float, days: int = K94_DAYS):
    """Bucket alasan SKIP entry lane D di jendela (read-only).

    Sumber: baris event_kind=NOTE & regime=D_MIGRATED dgn msg 'SKIP entry'.
    Return (n_total, [(label, count)] urut terbanyak) — fail-safe → (0, []).
    """
    cutoff = now - days * 86400
    n = 0
    cnt: dict = {}
    try:
        # utf-8-sig WAJIB: journal ditulis dgn BOM → kolom pertama jadi '\ufeffts'
        # dan float(row.get("ts")) = 0 → semua baris terbuang (bug 05/10).
        with open(journal, "r", encoding="utf-8-sig", errors="ignore", newline="") as fh:
            for row in csv.DictReader(fh):
                if (row.get("event_kind") or "").strip() != "NOTE":
                    continue
                if (row.get("regime") or "").strip() != "D_MIGRATED":
                    continue
                msg = row.get("msg") or ""
                if "SKIP entry" not in msg:
                    continue
                try:
                    ts = float(row.get("ts") or row.get("\ufeffts") or 0)
                except (TypeError, ValueError):
                    continue
                if ts < cutoff:
                    continue
                n += 1
                for label, needle in K94_SKIP_BUCKETS:
                    if needle in msg:
                        cnt[label] = cnt.get(label, 0) + 1
                        break
                else:
                    cnt["lainnya"] = cnt.get("lainnya", 0) + 1
    except Exception:
        return 0, []
    return n, sorted(cnt.items(), key=lambda kv: -kv[1])


def _k94_stats(state_dir, tokens, journal: Path, now: float, days: int = K94_DAYS):
    """Read-only. Hitung (cov, tot, cand, d_buy, d_last, cand_fresh, skips).

    `tokens` = universe yang BENAR-BENAR dipindai (bukan semua file state — ada
    257 file warisan di luar discovery; kalau dihitung, coverage mentok ~46% dan
    alarm palsu terus). cov = punya pool_created_ts; cand = punya umur >72j
    (kandidat siap jadi D_MIGRATED); d_buy/d_last = BUY D_MIGRATED di journal.
    """
    cov = tot = cand = cand_fresh = 0
    for tok in tokens:
        p = Path(state_dir) / f"{tok}.json"
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        tot += 1
        cts = d.get("pool_created_ts")
        if cts:
            cov += 1
            try:
                if now - float(cts) > 72 * 3600:
                    cand += 1
                    if _k94_bars_fresh(d, now):
                        cand_fresh += 1
            except (TypeError, ValueError):
                pass
    d_buy = 0
    d_last = 0.0
    cutoff = now - days * 86400
    try:
        # utf-8-sig WAJIB (fix 10/10): journal ditulis dgn BOM → kolom pertama jadi
        # '\ufeffts' → row.get("ts") = None → float(0) → **d_buy SELALU 0** dan
        # "terakhir: tak ada". Efeknya alarm K94 jadi POSITIF PALSU permanen
        # (syarat starvasi = d_buy==0 & cand>0 selalu True). Bug kembar dgn
        # _k94_skips (yang sudah di-fix 05/10); yang ini lolos karena semua
        # fixture tes menulis journal TANPA BOM.
        with open(journal, "r", encoding="utf-8-sig", errors="ignore", newline="") as fh:
            for row in csv.DictReader(fh):
                if (row.get("event_kind") or "").strip() != "BUY":
                    continue
                if (row.get("regime") or "").strip() != "D_MIGRATED":
                    continue
                try:
                    ts = float(row.get("ts") or 0)
                except (TypeError, ValueError):
                    continue
                if ts > d_last:
                    d_last = ts
                if ts >= cutoff:
                    d_buy += 1
    except (FileNotFoundError, OSError):
        pass
    return cov, tot, cand, d_buy, d_last, cand_fresh, _k94_skips(journal, now, days)


def _k94_tick(cycle_no: int, t_start: float, *, tokens=None, state_dir=None,
              journal=None, marker=None, tg=None) -> str | None:
    """K94: deteksi lane D kelaparan → alert TG. Return teks alert atau None.

    Starvasi = (0 BUY D_MIGRATED dlm jendela & ADA kandidat umur>72j) ATAU
    coverage pool_created_ts < K94_COV_MIN. Transisi sehat→sakit → ingatkan
    segera; sehat lagi → reset marker supaya episode berikutnya tidak tertunda.
    """
    now = time.time()
    state_dir = Path(state_dir) if state_dir else STATE_DIR
    journal = Path(journal) if journal else JOURNAL
    marker = Path(marker) if marker else K94_MARKER
    tokens = list(tokens) if tokens is not None else []
    if not tokens:
        return None
    mk: dict = {}
    try:
        mk = json.loads(marker.read_text(encoding="utf-8"))
    except Exception:
        mk = {}
    if now - float(mk.get("last_check") or 0) < 900:  # maks 1x/15 mnt
        return None
    if (now - t_start) < K94_WARMUP_S or cycle_no < K94_MIN_CYCLE:
        return None

    (cov, tot, cand, d_buy, d_last, cand_fresh,
     (n_skip, skips)) = _k94_stats(state_dir, tokens, journal, now)
    covpct = (cov / tot) if tot else 0.0
    starved = (d_buy == 0 and cand > 0) or (tot > 0 and covpct < K94_COV_MIN)
    last_alert = float(mk.get("last_alert") or 0)
    out = {"last_check": now, "last_alert": last_alert, "cov": cov, "tot": tot,
           "cand": cand, "d_buy": d_buy, "cand_fresh": cand_fresh,
           "skips": n_skip}
    try:
        if not starved:
            if last_alert:
                print(f"[{time.strftime('%H:%M')}] [K94] lane D sehat kembali "
                      f"(cov {cov}/{tot}, BUY {K94_DAYS}h={d_buy}) — alarm di-reset")
                out["last_alert"] = 0.0
            marker.write_text(json.dumps(out, indent=0), encoding="utf-8")
            return None
        if now - last_alert < K94_REPEAT_S:
            marker.write_text(json.dumps(out, indent=0), encoding="utf-8")
            return None
        _last = (time.strftime("%d/%m %H:%M", time.localtime(d_last))
                 if d_last else ">7 hari / tak ada")
        if covpct < K94_COV_MIN:
            hint = ("Akar masalah: pool_created_ts bolong → Gecko pool 429 → fallback "
                    "DexScreener tanpa created (lihat fix K93 di src/regime/engine.py)")
        elif not skips and cand_fresh == 0:
            hint = ("Tidak ada entry D yang di-evaluasi & semua kandidat bars-nya basi → "
                    "cek kline fetcher/discovery (K9), bukan gate entry")
        else:
            _top = skips[0][0] if skips else ""
            if "ghost" in _top:
                hint = ("Blocker dominan K24 ghost token: state melacak POOL bukan token "
                        "(pool-as-token, discovery lama) → kandidat ini tak akan pernah "
                        "bisa entry; perlu prune/repair identitas token")
            elif _top.startswith("K91"):
                hint = ("Blocker dominan K91 D quality (vol_ratio < 1) — BY-DESIGN "
                        "(keputusan 28/09: pelonggaran = rugi); lane D menunggu vol_ratio ≥ 1")
            elif _top.startswith("K9"):
                hint = ("Blocker dominan K9: bars 4h kandidat basi/kosong → fetch kline D "
                        "gagal atau token sudah mati (bukan gate entry)")
            elif "K29" in _top:
                hint = ("Blocker dominan K29 unit mismatch: token di-track di sisi QUOTE pool "
                        "→ mapping pool perlu diperbaiki")
            else:
                hint = f"Blocker dominan: {_top or 'tak ada SKIP tercatat'} — cek journal D_MIGRATED"
        _sk = " · ".join(f"{k} {v}" for k, v in skips[:6]) if skips else "tak ada SKIP tercatat"
        txt = (f"⚠️ [K94] LANE D STARVASI (regime engine hidup tapi D nol)\n"
               f"• BUY D_MIGRATED {K94_DAYS} hari: {d_buy} (terakhir {_last})\n"
               f"• coverage pool_created_ts: {cov}/{tot} ({covpct*100:.1f}%) "
               f"— ambang {K94_COV_MIN*100:.0f}%\n"
               f"• kandidat umur>72j (siap jadi D): {cand}\n"
               f"• kandidat bars 4h segar (<{K94_STALE_BAR_S // 3600}j): {cand_fresh}/{cand}\n"
               f"• entry D di-skip {n_skip}x dlm {K94_DAYS} hari → {_sk}\n"
               f"{hint}")
        print(f"[{time.strftime('%H:%M')}] {txt}")
        (tg or _tg_send)(txt)
        out["last_alert"] = now
        marker.write_text(json.dumps(out, indent=0), encoding="utf-8")
        return txt
    except Exception:
        return None  # fail-open: watchdog tidak boleh mengganggu cycle


def tok_addr(st, rel: str) -> str:
    """Alamat token base dari relationship Gecko (format chain_0x.../chain_<addr>)."""
    if "_" in (rel or ""):
        return rel.split("_", 1)[1]
    return (st.token or "").split("_", 1)[-1]


def _near_momentum(st) -> bool:
    """Kandidat momentum = demand hidup kecuali holders belum terbukti.
    Fetch holders hanya untuk token ini (hemat kuota Birdeye)."""
    return (st.vol_expanding() and st.liq_rising()
            and not (st.holders_history and st.holders_rising()))


def _fetch_gmgn_info(token_addr: str) -> dict:
    """Info GMGN (holder_count + launchpad) — kuota terpisah dari Birdeye.
    Dipakai: fallback holders + flag migrated (PDF bab 3-D)."""
    try:
        from trenches.gmgn_enrich import enrich_token
        info = enrich_token(token_addr, "robinhood", with_holders=False) or {}
        # K33: dev-stats utk journal (creator rug-history — pola RugCheck)
        return {"holders": info.get("holder_count"),
                "launchpad": info.get("launchpad"),
                "dev_launch_count": info.get("dev_launch_count"),
                "dev_twitter_tokens": info.get("dev_twitter_tokens"),
                "dev_creator_status": info.get("dev_creator_status")}
    except Exception:
        return {}


def _fetch_holders(token_addr: str, attempts: int = 2) -> int | None:
    """Holders count via Birdeye. Rate limit Birdeye = HTTP 400 + success:false
    (lesson: bukan exception level) → backoff 30s antar attempt."""
    key = None
    envp = ROOT / ".env"  # BIRDEYE_API_KEY ada di trenches .env
    for line in open(envp, encoding="utf-8", errors="ignore"):
        if line.startswith("BIRDEYE_API_KEY="):
            key = line.split("=", 1)[1].strip()
    if not key:
        return None
    url = (f"https://public-api.birdeye.so/defi/v3/token/holder?"
           f"address={token_addr}&mode=wallet")
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, headers={
                "X-API-KEY": key, "x-chain": "robinhood", "Accept": "application/json"})
            raw = urllib.request.urlopen(req, timeout=15).read()
            d = json.loads(raw)
            if d.get("success") is False:
                time.sleep(30)  # compute units limit — backoff
                continue
            data = d.get("data") or {}
            holders = data.get("totalHolders") or data.get("holders") or 0
            return int(holders) if holders else None
        except Exception:
            time.sleep(10)
    # Birdeye habis → GMGN (kuota terpisah)
    return _fetch_gmgn_info(token_addr).get("holders")




def _oh_gecko(cfg, pool_id: str):
    """[c 07/10] OHLCV 4h PER-POOL (satu jalur, dipakai 3x di bawah).

    Semua bar wajib dari pool: bar per-token (GMGN kline) tak terikat identitas
    pool → akar kontaminasi kelas MARIO/FAMI (K20/K96). Return list ascending.
    """
    _o = _gecko_json(
        f"{cfg.geckoterminal_base}/networks/{cfg.network}/pools/{pool_id}"
        f"/ohlcv/hour?aggregate=4&limit=100&currency=usd")
    return sorted(_o["data"]["attributes"]["ohlcv_list"])


def _fill_label(msg: str, fill_pct: float, label_pct):
    """[label 07/10] Keterangan fill vs level NOMINAL di msg SELL (tanpa ubah perilaku).

    K13b menimpa harga SELL dgn live px saat terdeteksi, tapi `msg` tetap menyebut
    level nominal ("TP +40%") → baris terbaca kontradiktif bila harga sudah retrace.
    Hasil: "TP +40% [fill +0.3% vs label +40.0%]".
    """
    if label_pct is None:
        return msg
    return "%s [fill %+.1f%% vs label %+.1f%%]" % (msg, fill_pct, label_pct)


def _dexscreener_snapshot(token_addr: str, pool_hint: str | None = None,
                          network: str = "robinhood"):
    """Fallback metadata pool saat Gecko 429: harga/mcap/liq/vol via DexScreener
    (kuota terpisah, sangat murah). Return dict atau None.

    K24: token RH 64-hex sering 0 pairs via /tokens/{addr} — coba juga
    endpoint per-pool /pairs/{chain}/{pool} yang terbukti hidup untuk pool yg sama.
    """
    snapshots = []
    try:
        url = f"https://api.dexscreener.com/latest/dex/tokens/{token_addr}"
        req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                   "User-Agent": "Mozilla/5.0"})
        d = json.loads(urllib.request.urlopen(req, timeout=15).read())
        snapshots = list(d.get("pairs") or [])
    except Exception:
        pass
    if not snapshots and pool_hint:
        try:
            url = (f"https://api.dexscreener.com/latest/dex/pairs/"
                   f"{network}/{pool_hint}")
            req = urllib.request.Request(url, headers={
                "Accept": "application/json", "User-Agent": "Mozilla/5.0"})
            d = json.loads(urllib.request.urlopen(req, timeout=15).read())
            if d.get("pair"):
                snapshots = [d["pair"]]
        except Exception:
            pass
    if not snapshots:
        return None
    # pilih pair terbesar by liquidity (atau match pool_hint)
    best = None
    for p_ in snapshots:
        if pool_hint and (p_.get("pairAddress") or "").lower() == pool_hint.lower():
            best = p_; break
    best = best or max(snapshots, key=lambda p_: float((p_.get("liquidity") or {}).get("usd") or 0))
    liq = float((best.get("liquidity") or {}).get("usd") or 0)
    fdv = float(best.get("fdv") or best.get("marketCap") or 0)
    px = float(best.get("priceUsd") or 0)
    h24 = float((best.get("volume") or {}).get("h24") or 0)
    # K93 (05/10): pairCreatedAt (ms epoch) → pool_created_ts. Jalur Gecko pool
    # kena 429 (kuota per-IP) → fallback DexScreener TIDAK pernah mengisi
    # pool_created_ts → age_s()=None → regime D (migrated via launchpad+72j) &
    # A_EARLY mati total (bukti: 643/704 state created=None, D terakhir 17/09).
    return {"price": px, "mcap": fdv, "liq": liq, "vol24": h24,
            "pair": best.get("pairAddress"), "dex": best.get("dexId"),
            "created_ms": best.get("pairCreatedAt")}


# ---------- data fetch ----------
def _gecko_json(url: str, timeout: int = 20):
    req = urllib.request.Request(url, headers={
        "Accept": "application/json", "User-Agent": "Mozilla/5.0 (regime-engine)"})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def fetch_token_state(cfg: RegimeConfig, token: str, symbol: str,
                      pool: str, prev: TokenState | None) -> TokenState | None:
    """Fetch snapshot → TokenState. Gecko primary; DexScreener (metadata) +
    GMGN kline (bars) fallback saat Gecko 429 — kuota IP dibagi semua proses."""
    pool_created_ts = None
    px = mcap = liq = 0.0
    rel = ""
    _ghost = False  # K24: token bukan base/quote pool (pool-as-token, discovery lama)
    _unit_mismatch = False  # K29: token-as-quote → bars = satuan BASE pool
    # ── 1. Metadata pool: Gecko dulu, DexScreener fallback ──
    try:
        pool_data = _gecko_json(
            f"{cfg.geckoterminal_base}/networks/{cfg.network}/pools/{pool}")["data"]
        a = pool_data["attributes"]
        rel = (pool_data.get("relationships", {}).get("base_token", {})
               .get("data", {}).get("id", "") or "")
        px = float(a.get("base_token_price_usd") or 0)
        # K20: pool bisa punya token yg di-track sbg QUOTE (mis. JINQIAN/FAMI dgn FAMI=quote).
        # Verifikasi base token == token di-track; jika bukan, pakai quote_token_price_usd.
        _rel_base = (pool_data.get("relationships", {}).get("base_token", {})
                     .get("data", {}).get("id", "") or "")
        _rel_base_addr = _rel_base.split("_", 1)[1] if "_" in _rel_base else ""
        _rel_quote = (pool_data.get("relationships", {}).get("quote_token", {})
                      .get("data", {}).get("id", "") or "")
        _rel_quote_addr = _rel_quote.split("_", 1)[1] if "_" in _rel_quote else ""
        _unit_mismatch = False  # K29: token-as-quote → OHLCV bars = satuan BASE
        if _rel_base_addr and _rel_base_addr.lower() != token.lower():
            if _rel_quote_addr and _rel_quote_addr.lower() == token.lower():
                _qt = float(a.get("quote_token_price_usd") or 0)
                if _qt > 0:
                    px = _qt  # token di-track adalah QUOTE di pool ini
                    # K29: OHLCV pool = harga BASE dalam USD, bukan token kita.
                    _unit_mismatch = True
            else:
                # K24 ghost-guard: tracked bukan base MAUPUN quote (16 token
                # pool-as-token, pool_address==token). Harga base/quote ETH dsb
                # tidak boleh dipakai (px=ETH $2420 → poison P/L & K13).
                # Harga nanti diambil dari bar close (unit sama dgn entry).
                _ghost = True
                px = 0.0
        # K24 fix: fdv tidak ada di response pool Gecko — pakai fdv_usd
        # (konsisten dgn path DexScreener yg pakai FDV; fallback market_cap_usd).
        # Sebelumnya: NameError `fdv` → Gecko sukses pun masuk except → semua
        # beban ke DexScreener → cascade 429 "fetch gagal".
        fdv_g = float(a.get("fdv_usd") or 0) or float(a.get("market_cap_usd") or 0)
        mcap = fdv_g if fdv_g > 0 else px * 1e9
        liq = float(a.get("reserve_in_usd") or 0)
        pool_created_ts = _parse_ts(a.get("pool_created_at"))
    except Exception:
        tok_hint = token if token.startswith("0x") else (pool if pool.startswith("0x") and len(pool) == 40 else token)
        ds = _dexscreener_snapshot(tok_hint, pool_hint=pool if pool.startswith("0x") else None,
                                   network=cfg.network)
        if not ds or ds["price"] <= 0:
            return None
        px, mcap, liq = ds["price"], ds["mcap"], ds["liq"]
        pool = ds.get("pair") or pool
        rel = f"{cfg.network}_{tok_hint}"
        # K93 (05/10): DexScreener pairCreatedAt (ms) → pool_created_ts. Ini satu-
        # satunya sumber umur pool saat Gecko 429 (jalur yg jalan hampir selalu).
        try:
            _cms = ds.get("created_ms")
            if _cms:
                pool_created_ts = float(_cms) / 1000.0
        except (TypeError, ValueError):
            pool_created_ts = None

    if _ghost:
        # K24: ghost token — harga live tidak valid, tapi state tetap dibuat
        # dgn bars (metrik candle valid, satuan sama). Tanpa bars → None
        # (dicek setelah fetch bars di bawah).
        pass
    elif px <= 0 or mcap <= 0:
        return None

    # ── 2. Bars 4h: Gecko OHLCV → GMGN kline fallback (K24) ──
    # K24 bukti 03/09: gmgn-cli MENERIMA 40-hex (PONS OK) tapi MENOLAK 64-hex
    # ("Invalid --address") — jangan buang waktu untuk token 64-hex; untuk
    # 64-hex langsung retry Gecko OHLCV (per-pool, terbukti fresh 0.9j).
    bars = None
    _barsrc = ""   # [B 07/10] sumber bar: gecko (per-pool) | gmgn (per-token) | prev
    try:
        bars = _oh_gecko(cfg, pool)
        _barsrc = "gecko"
    except Exception:
        for _w in (3.0, 8.0):   # [c 07/10] 429 Gecko transien ≠ alasan turun ke bar per-token
            try:
                time.sleep(_w)
                bars = _oh_gecko(cfg, pool)
                _barsrc = "gecko_retry"
                break
            except Exception:
                pass
    if not bars:
        # [c 07/10] jalur tengah: pool dari DS (paling likuid) → OHLCV per-POOL
        try:
            _mk = _dexscreener_snapshot(token, pool_hint=pool, network=cfg.network) or {}
            _p2 = str(_mk.get("pair") or "")
            if _p2 and _p2.lower() != str(pool).lower():
                bars = _oh_gecko(cfg, _p2)
                _barsrc = "gecko_ds"
                pool = _p2          # adopsi pool DS → identitas = basis yg dipakai
        except Exception:
            pass
    if not bars:
        tok_addr2 = rel.split("_", 1)[1] if "_" in rel else token
        if len(tok_addr2) == 42:  # 0x + 40 hex → GMGN bisa handle
            try:
                chain = "sol" if cfg.network == "solana" else cfg.network
                from trenches.gmgn_kline import gmgn_kline
                rows_g = gmgn_kline(tok_addr2, chain, resolution="4h", max_candles=100)
                if rows_g:
                    bars = sorted(rows_g)
                    _barsrc = "gmgn"
            except Exception:
                pass
        # [c 07/10] 64-hex: tak perlu cabang khusus — gecko/retry/gecko_ds sudah dicoba di atas.
    if not bars and prev and prev.bars_4h:
        bars = prev.bars_4h  # pakai bars lama, metadata tetap di-update
        _barsrc = "prev"
    if not bars:
        return None

    st = prev or TokenState(token=token, symbol=symbol, pool_address=pool)
    if not prev or (st.symbol and st.symbol == token[:8]):
        # K20: resolve symbol ASLI dari token info (discovery kirim token[:8])
        try:
            _ti = _gecko_json(
                f"{cfg.geckoterminal_base}/networks/{cfg.network}/tokens/{token}")["data"]
            _si = (_ti.get("attributes", {}) or {}).get("symbol")
            if _si:
                st.symbol = _si[:12]
        except Exception:
            pass
    st.now_ts = time.time()
    st._live_px = (None if _ghost else px)  # K24: ghost → tanpa live px (K13 off)
    st.pool_created_ts = pool_created_ts or st.pool_created_ts
    st.pool_address = pool  # K48a: sinkron state dgn pool meta (migrasi pool RKST USDG)
    st.mcap_usd = mcap
    st.liquidity_usd = liq
    st.bars_4h = trim_bars(bars)
    st.bar_src = _barsrc  # [B 07/10] basis mana yang dipakai bar (per-pool vs per-token)
    # K43: unit-sanity — bar price harus 1 skala dgn live px pool.
    # Kasus RKST: pool RKST/SPCX, bars = harga SPCX ($150) bukan RKST ($0.0077)
    # → entry 20.000x salah → K13 live-check SL -100% instan.
    # K43b (2 bug): (1) cek dulu jalan SEBELUM st.bars_4h di-assign → token
    # fresh (prev=None) selalu skip; (2) hasilnya ditimpa line
    # `st._unit_mismatch = bool(_unit_mismatch)` warisan K29 → tak persist.
    # Keduanya diperbaiki: cek SETELAH bars di-assign + MERGE dgn flag K29.
    _ratio_bad = False
    if (not _ghost) and px and px > 0 and st.bars_4h:
        _last_close = float(st.bars_4h[-1][4] or 0)
        if _last_close > 0:
            _ratio = _last_close / px
            if _ratio > 50.0 or _ratio < 0.02:
                _ratio_bad = True  # blok BUY + skip live-check (pola K29)
    if _ghost:
        st._ghost = True  # penanda utk loop utama: jangan BUY (tanpa harga live valid)
    # K29: token-as-quote → bars dlm satuan BASE pool, bukan token kita.
    # Posisi lama tetap exit-only (unit internal konsisten), BUY baru diblok.
    st._unit_mismatch = bool(_unit_mismatch) or _ratio_bad
    # liq history
    st.liq_history = (st.liq_history or [])[-10:] + [liq]
    # holders history (PDF bab 24 #2: holders ↑) — kandidat momentum saja (hemat kuota)
    prev_holders = (prev.holders_history or []) if prev else []
    if len(prev_holders) < 6 or _near_momentum(st):
        h = _fetch_holders(tok_addr(st, rel))
        if h:
            st.holders = h
            st.holders_history = (prev_holders or [])[-11:] + [h]
    # launchpad flag: sekali per token (persist di state) — bukan cuma kandidat momentum
    gi = None  # K33b: init agar tidak NameError saat launchpad flag sudah persist
    if not getattr(st, "launchpad", None):
        gi = _fetch_gmgn_info(tok_addr(st, rel))
        st._gmgn_launchpad = gi.get("launchpad")
    # K33: dev-stats utk ctx journal BUY (creator rug-history — pola RugCheck).
    # Ambil sekali per token (persist): dev profil tidak berubah siginifikan.
    if not getattr(st, "_dev_stats", None):
        if gi is None:
            gi = _fetch_gmgn_info(tok_addr(st, rel))
        _ds = {"dev_launch_count": gi.get("dev_launch_count"),
               "dev_twitter_tokens": gi.get("dev_twitter_tokens"),
               "dev_creator_status": gi.get("dev_creator_status")}
        if any(v is not None for v in _ds.values()):
            st._dev_stats = _ds
    # migrated flag (PDF bab 3-D): token launchpad yang sudah keluar fase early
    # (umur >72j) berarti sudah gradusi ke pool AMM.
    try:
        st.migrated = bool(pool_data.get("attributes", {}).get("migrated_pool"))
    except Exception:
        pass
    # launchpad PERSIST: sekali terdeteksi via GMGN, tersimpan di state selamanya
    # (fix: dulu flag hilang tiap restart krn hanya di-set kandidat momentum)
    if not st.launchpad and getattr(st, "_gmgn_launchpad", None):
        st.launchpad = st._gmgn_launchpad
    if not st.migrated and st.launchpad:
        age = st.age_s()
        if age and age > 72 * 3600:
            st.migrated = True
    return st


def _parse_ts(s: str | None) -> float | None:
    if not s:
        return None
    try:
        from datetime import datetime
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


# ---------- strategy factory ----------
def _make_strategy(regime: str, cfg: RegimeConfig, st: TokenState,
                   capital: float):
    if regime == "A_EARLY":
        return EarlyStrategy(cfg, st.token, st.symbol, capital)
    if regime == "C_POSTPUMP":
        return PostPumpStrategy(cfg, st.token, st.symbol, capital, mcap_usd=st.mcap_usd)
    # K71b: B_MOMENTUM entry DISABLED (bukti: RKST -100% x3 = -$3.000; minggu ini 2 SELL -100%/+0.3%). Exit-only — posisi lama tetap dikelola.
    if regime == "B_MOMENTUM":
        if getattr(cfg, "b_mom_entry_disabled", True):
            return None
        return MomentumStrategy(cfg, st.token, st.symbol, capital)
    if regime == "D_MIGRATED":
        return MigratedStrategy(cfg, st.token, st.symbol, capital)
    return None


def _new_strategy_warmed(regime: str, cfg: RegimeConfig, st: TokenState):
    """Buat strategy FRESH utk regime + WARM-UP REPLAY (lesson trenches):
    feed SEMUA bar history supaya baseline/peak/pumped terbentuk — tanpa ini
    strategy butuh 30+ cycle untuk "mengingat" pasar (C tidak pernah entry →
    bug yang ini). Hanya dipanggil saat TIDAK ada posisi yang di-restore
    (anti double-buy). Replay = state machine SAJA; event TIDAK dijurnal.
    K6 fix: replay TIDAK BOLEH membuat posisi — entry hanya dari bar LIVE
    (bar terakhir) yang dijurnal. Posisi/tranches dari replay di-reset.
    """
    s = _make_strategy(regime, cfg, st, cfg.capital_usd)
    if s is not None and getattr(st, "gate_ts", None):
        # [a 07/10] pulihkan penanda bar gate ENTRY → "n bar" tak reset tiap restart
        s.__dict__.setdefault("_gate_ts", {}).update(dict(st.gate_ts))
    if s is None or not st.bars_4h or regime not in ("A_EARLY", "C_POSTPUMP"):
        return s
    from .state import Bar4H as _B
    for _b in st.bars_4h[:-1]:
        s.on_bar(_B(*_b))
    # K6 fix: buang posisi & tranche yang terbentuk selama replay (state machine
    # SAJA, bukan trade). Baseline/peak/pumped TETAP ter-set utk bar live.
    s.pos = None
    if hasattr(s, "tranches"):
        s.tranches = []
    return s




# ---------- K95: guard identitas token (poolId V4 / alamat pool ≠ token) ----------
_HEXCHARS = set("0123456789abcdefABCDEF")


def is_token_ident(tok: str) -> bool:
    """True bila `tok` berbentuk alamat EVM 20-byte (0x + 40 hex).

    K95 (05/10): cache kline di data/robinhood_pools/ pernah memakai nama file =
    poolId V4 (bytes32: 0x + 64 hex) dan alamat pool. Engine memakai f.stem
    sebagai token → lahir state "ghost" yang tak akan pernah bisa entry
    (48% skip lane D: K24 ghost 67x / 7 hari). Nama file bukan alamat 20-byte
    = bukan token, jangan masuk universe.
    """
    if not tok or len(tok) != 42:
        return False
    if tok[:2].lower() != "0x":
        return False
    return all(c in _HEXCHARS for c in tok[2:])


def filter_token_idents(data: dict) -> tuple:
    """Saring {token: meta} → (bersih, daftar-id-dibuang).

    Buang entri yang (a) bukan alamat token 20-byte, atau (b) placeholder
    pool-as-token (meta['pool'] == token) — dua-duanya dijamin ghost K24.
    Dipakai saat memuat discovery persisten supaya junk lama tak masuk universe.
    """
    clean, dropped = {}, []
    for k, v in (data or {}).items():
        _p = str(v.get("pool") or "").lower() if isinstance(v, dict) else ""
        if not is_token_ident(k) or (_p and _p == k.lower()):
            dropped.append(k)
            continue
        clean[k] = v
    return clean, dropped


def discover_new_pools(cfg, max_new: int = 16) -> list:
    """Discovery token BARU utk Regime A (PDF bab 3-A): trending pools RH,
    kandidat = pool muda <72 jam. Return [{token,symbol,pool,age_h}].
    K10 tahap-1: scan page 1-3 trending (sebelumnya page 1 saja) — perluas
    mata tanpa mengubah filter.
    K10 tahap-2 (02/09, pemicu tercapai: discovery n=16>=15; cohort
    discovery 6W/4L avg +12,5%/token vs statis -14,2%): max_new 8 → 16
    (sumber terbukti paling sehat; estimasi +2-4 menit/cycle)."""
    out = []
    seen_pools: set = set()
    for _page in (1, 2, 3):
        if len(out) >= max_new:
            break
        try:
            d = _gecko_json(
                f"{cfg.geckoterminal_base}/networks/{cfg.network}/trending_pools?page={_page}")
        except Exception:
            continue  # satu page gagal (429 dsb) → lanjut page berikutnya
        for p in d.get("data", [])[:20]:
            if len(out) >= max_new:
                break
            pid = p.get("id") or ""
            if pid in seen_pools:
                continue
            seen_pools.add(pid)
            a = p.get("attributes", {})
            rel = (p.get("relationships", {}).get("base_token", {})
                   .get("data", {}).get("id", "") or "")
            if "_" not in rel:
                continue
            tok = rel.split("_", 1)[1]
            created = a.get("pool_created_at")
            age_h = None
            if created:
                try:
                    from datetime import datetime
                    age_h = (time.time() - datetime.fromisoformat(
                        created.replace("Z", "+00:00")).timestamp()) / 3600
                except Exception:
                    pass
            if age_h is not None and age_h <= 72:
                # K20: symbol asli di-resolve dari token info saat fetch pertama;
                # nama pool "JINQIAN / FAMI" TIDAK menjamin base = nama pertama.
                out.append({"token": tok,
                            "symbol": tok[:8],
                            "pool": pid, "age_h": round(age_h, 1)})
    return out


# ---------- K28: smart-money flow discovery (PDF bab B: smart wallets aktif) ----------
def _fetch_smartmoney_flow(chain: str, min_net_usd: float = 300.0,
                           min_wallets: int = 2, window_h: int = 6) -> list:
    """K28 lapis-1 — agregasi net-flow smart money (gmgn-cli) window_h jam.
    Return [{token, symbol, net_usd, wallets, buy, sell}] terurut net desc.
    Fail-open: error/CLI tidak ada → [] (jangan ganggu cycle)."""
    try:
        import subprocess as _sp
        _cmd = str(Path(os.environ.get("APPDATA", "")) / "npm" / "gmgn-cli.cmd")
        r = _sp.run([_cmd if Path(_cmd).exists() else "gmgn-cli",
                     "track", "smartmoney", "--chain", chain,
                     "--limit", "200", "--raw"],
                    capture_output=True, text=True, timeout=90)
        if r.returncode != 0:
            return []
        j = json.loads(r.stdout)
        lst = j.get("list") if isinstance(j, dict) else j
        if not lst:
            return []
        flow: dict = {}
        now = time.time()
        for t in lst:
            try:
                if now - int(t.get("timestamp", 0)) > window_h * 3600:
                    continue
                addr = (t.get("base_address") or "").lower()
                if not addr or addr == "0x0000000000000000000000000000000000000000":
                    continue
                f = flow.setdefault(addr, {"symbol": "?", "buy": 0.0, "sell": 0.0,
                                           "wallets": set()})
                f["symbol"] = (t.get("base_token") or {}).get("symbol") or "?"
                amt = float(t.get("amount_usd") or 0)
                if t.get("side") == "buy":
                    f["buy"] += amt
                else:
                    f["sell"] += amt
                if t.get("maker"):
                    f["wallets"].add(t["maker"])
            except Exception:
                continue
        out = []
        for addr, f in flow.items():
            net = f["buy"] - f["sell"]
            if net >= min_net_usd and len(f["wallets"]) >= min_wallets:
                out.append({"token": addr, "symbol": f["symbol"],
                            "net_usd": round(net), "wallets": len(f["wallets"]),
                            "buy": round(f["buy"]), "sell": round(f["sell"])})
        out.sort(key=lambda x: -x["net_usd"])
        return out
    except Exception:
        return []


# ---------- K41: TradeCamel rankings (anonymous session, data 442 trader) ----------
_TC_SESSION = {"cookie": None, "ts": 0.0}


def _tc_get(path: str):
    """K41 — GET tradecamel.lol API dgn anonymous session (auto-renew)."""
    import urllib.request as _u
    now = time.time()
    if not _TC_SESSION["cookie"] or now - _TC_SESSION["ts"] > 6 * 3600:
        op = _u.build_opener(_u.HTTPRedirectHandler())
        r = op.open(_u.Request("https://tradecamel.lol/",
                               headers={"User-Agent": "Mozilla/5.0 (regime-engine)"}),
                    timeout=20)
        _TC_SESSION["cookie"] = (r.headers.get("Set-Cookie") or "").split(";")[0]
        _TC_SESSION["ts"] = now
        if not _TC_SESSION["cookie"]:
            raise OSError("no tc_s session cookie")
    req = _u.Request(f"https://tradecamel.lol{path}",
                     headers={"User-Agent": "Mozilla/5.0 (regime-engine)",
                              "Accept": "application/json",
                              "Cookie": _TC_SESSION["cookie"]})
    return json.loads(_u.urlopen(req, timeout=30).read())


def _fetch_tc_elite(min_hit_rate: int = 55, min_closed: int = 15,
                    min_pnl30d: float = 0.0) -> dict:
    """K41 — elite follow-list dari TradeCamel rankings (442 trader).

    Kriteria: hitRate >= min_hit_rate & closedCount >= min_closed &
    pnl30d >= min_pnl30d. Return {handle_lower: {hitRate, typical, pnl30d,
    closedCount, followers, clan}}. Fail-open → {}."""
    try:
        data = _tc_get("/api/rankings")
        rows = data.get("rows") or []
        out: dict = {}
        for row in rows:
            try:
                handle = (row.get("handle") or "").lower()
                hr = row.get("hitRate")
                closed = int(row.get("closedCount") or 0)
                pnl30 = row.get("pnl30d")
                if not handle or hr is None or pnl30 is None:
                    continue
                if hr < min_hit_rate or closed < min_closed or pnl30 < min_pnl30d:
                    continue
                out[handle] = {"hitRate": hr, "typical": row.get("typical"),
                               "pnl30d": float(pnl30), "closedCount": closed,
                               "followers": row.get("followers"),
                               "clan": row.get("clan")}
            except Exception:
                continue
        return out
    except Exception:
        return {}


# ---------- K40: trader archetype (robinhoodtrenches /api/traders) ----------
def _fetch_trader_archetypes(min_win_rate: float = 0.50,
                             min_closed: int = 5,
                             min_realized: float = 0.0) -> dict:
    """K40 — klasifikasi arketipe 108 wallet fomo.family dari /api/traders.

    Return {address_lower: {"handle", "archetype", "win_rate", "realized_pnl",
                            "follow": bool}}
    Arketipe:
      SNIPER       WR>=50%, realized>0, b:s < 3  (entry+exit layak dicopy)
      AKUMULATOR   b:s >= 3                      (copy ENTRY saja, buang exit)
      PROFIT_TAKER realized > unrealized         (exit cepat, copy timing)
    Follow-list: WR >= min_win_rate & closed >= min_closed & realized >= min_realized.
    Fail-open: error → {}."""
    try:
        import urllib.request as _u
        req = _u.Request("https://robinhoodtrenches.com/api/traders",
                         headers={"User-Agent": "Mozilla/5.0 (regime-engine)",
                                  "Accept": "application/json"})
        traders = json.loads(_u.urlopen(req, timeout=20).read())
        if not isinstance(traders, list):
            return {}
        out: dict = {}
        for t in traders:
            try:
                addr = (t.get("address") or "").lower()
                if not addr:
                    continue
                closed = int(t.get("closed_trades") or 0)
                wins = int(t.get("wins") or 0)
                wr = (wins / closed) if closed > 0 else None
                buys = float(t.get("buys") or 0)
                sells = float(t.get("sells") or 0)
                bs = buys / sells if sells > 0 else 99.0
                realized = float(t.get("realized_pnl") or 0)
                unreal = float(t.get("unrealized_pnl") or 0)
                if closed >= 3 and wr is not None and wr >= 0.6 and realized > 0:
                    arch = "SNIPER"
                elif bs >= 3.0:
                    arch = "AKUMULATOR"
                elif realized > 0 and realized > unreal:
                    arch = "PROFIT_TAKER"
                elif closed >= 3 and wr is not None and wr >= 0.5:
                    arch = "SNIPER"
                else:
                    arch = "UNKNOWN"
                follow = bool(wr is not None and wr >= min_win_rate
                              and closed >= min_closed and realized >= min_realized)
                out[addr] = {"handle": t.get("handle") or addr[:10],
                             "archetype": arch,
                             "win_rate": wr,
                             "realized_pnl": realized,
                             "unrealized_pnl": unreal,
                             "follow": follow}
            except Exception:
                continue
        return out
    except Exception:
        return {}


# ---------- K38: whale-tape flow (robinhoodtrenches.com, publik tanpa key) ----------
def _fetch_whale_tape_flow(min_net_usd: float = 50_000.0,
                           min_wallets: int = 2,
                           max_sells: int = 1,
                           window_h: float = 6.0) -> list:
    """K38 — agregasi net-flow whale dari tape fomo.family (robinhoodtrenches
    /api/tape, publik). Token dgn net-buy >= min_net_usd dari >= min_wallets
    whale berbeda & sells <= max_sells dalam window_h jam → kandidat akumulasi.
    Return [{token,symbol,net_usd,wallets,buys,sells}] terurut net desc.
    Fail-open: error → [] (jangan ganggu cycle)."""
    try:
        import urllib.request as _u
        req = _u.Request("https://robinhoodtrenches.com/api/tape",
                         headers={"User-Agent": "Mozilla/5.0 (regime-engine)",
                                  "Accept": "application/json"})
        tape = json.loads(_u.urlopen(req, timeout=20).read())
        if not isinstance(tape, list) or not tape:
            return []
        now = time.time()
        flow: dict = {}
        for t in tape:
            try:
                ts = float(t.get("ts") or 0)
                if now - ts > window_h * 3600:
                    continue
                addr = (t.get("token") or "").lower()
                if not addr or addr == "0x0000000000000000000000000000000000000000":
                    continue
                f = flow.setdefault(addr, {"symbol": t.get("symbol") or "?",
                                           "buys": 0.0, "sells": 0.0,
                                           "wallets": set()})
                amt = float(t.get("usd") or 0)
                if t.get("side") == "buy":
                    f["buys"] += amt
                else:
                    f["sells"] += amt
                if t.get("wallet"):
                    f["wallets"].add(t["wallet"])
            except Exception:
                continue
        out = []
        for addr, f in flow.items():
            net = f["buys"] - f["sells"]
            if net >= min_net_usd and len(f["wallets"]) >= min_wallets                     and (f["sells"] == 0 or f["buys"] / max(1.0, f["sells"]) >= 4.0):
                out.append({"token": addr, "symbol": f["symbol"],
                            "net_usd": round(net), "wallets": len(f["wallets"]),
                            "buys": round(f["buys"]), "sells": round(f["sells"])})
        out.sort(key=lambda x: -x["net_usd"])
        return out
    except Exception:
        return []


# ---------- main loop ----------
def _k85_watch_loop(cfg: RegimeConfig, stop_event=None) -> None:
    """K85 (18/09, keputusan user) — real-time SL watch loop.

    Background thread: tiap WATCH_INTERVAL_S cek harga live HANYA open
    positions (bukan seluruh universe), eksekusi SL segera saat live_px
    menembus SL (tanpa konfirmasi — proteksi rugi, K13 keputusan).
    Menutup celah intra-bar crash: 39 posisi (10.8%) loss melebihi SL,
    PnL -$17.5K vs -$11.55K kalau SL tepat → +$5.991 terselamatkan.
    Paper: exit dijurnal via _journal_write dgn exit_mode="k85_live".
    """
    from .base import Event
    import threading
    interval = getattr(cfg, "k85_watch_interval_s", 180.0)
    print(f"[K85] real-time SL watch loop aktif (interval {interval:.0f}s)")
    while True:
        try:
            # 1. kumpulkan open positions dari strategies global K85 registry
            for token16, entry in list(_K85_OPEN.items()):
                st, strat, meta = entry.get("st"), entry.get("strat"), entry.get("meta", {})
                pos = getattr(strat, "pos", None)
                if pos is None:
                    _K85_OPEN.pop(token16, None)
                    continue
                token_full = entry.get("token_full") or ""
                live_px = _k85_fetch_price(token_full)
                if not live_px:
                    continue
                sl = getattr(pos, "sl_px", None)
                trail = getattr(pos, "trail_pct", None)
                peak = getattr(pos, "trail_peak", None)
                exit_reason = None
                if sl and live_px <= sl:
                    exit_reason = f"K85 real-time SL: live ${live_px:.6g} ≤ SL ${sl:.6g} (intra-bar crash)"
                elif trail and peak:
                    live_peak = max(peak, live_px)
                    pos.trail_peak = live_peak
                    if live_px < live_peak * (1 - trail):
                        exit_reason = (f"K85 real-time trailing: ${live_px:.6g} < "
                                       f"peak ${live_peak:.6g} - {trail*100:.0f}% (intra-bar)")
                if exit_reason:
                    outcome = (live_px / pos.price - 1) * 100 if pos.price else None
                    ev = Event(kind="SELL", price=live_px, usd=0.0,
                               regime=strat.regime, outcome_pct=outcome, msg=exit_reason)
                    # K85-fix: hitung MFE dari trail_peak live (peak tracking)
                    # supaya evaluasi tidak bolong data (17/20 exits tanpa MFE).
                    _ctx = {"exit_mode": "k85_live", "k85_tracked": True}
                    try:
                        _peak = getattr(pos, "trail_peak", None)
                        if _peak and pos.price:
                            _mfe = (_peak / pos.price - 1) * 100
                            ev.mfe_pct = _mfe
                            _ctx["mfe_pct"] = round(_mfe, 2)
                    except Exception:
                        pass
                    ev.ctx = _ctx
                    _journal_write(token16, meta.get("symbol", token16[:8]),
                                   strat.regime, ev, ctx=ev.ctx, cfg=cfg)
                    # [DIAG-L2 07/10] jalur K85 (exit live intra-bar) WAJIB ikut
                    # tercatat — tanpa ini sebagian exit besar (K85 SL/trailing)
                    # lolos dari audit basis. bar=None: tak ada bar di thread ini.
                    try:
                        from .exit_diag import log_exit as _diag_exit
                        _pd = {}
                        try:
                            _pd = asdict(pos)
                        except Exception:
                            _pd = dict(getattr(pos, "__dict__", {}) or {})
                        _diag_exit(ev=ev, st=st, pos_dict=_pd, bar=None,
                                   entry_px_used=getattr(pos, "price", None),
                                   live_px=live_px, ev_price_raw=live_px,
                                   ev_pct_raw=outcome, ev_src="k85_live")
                    except Exception:
                        pass
                    strat.pos = None
                    _K85_OPEN.pop(token16, None)
                    # fix 04/10: bersihkan state file DI TITIK EXIT, jangan nunggu cycle
                    # berikutnya. Dulu `strategy_pos` ditulis ulang hanya kalau token itu
                    # masih discan di cycle berikutnya → token yang keluar watchlist
                    # tetap tampak "open" di logs/regime_state (kasus CRADLE 0x285a9d:
                    # SELL 15:50, file tetap bilang open @14:53 → viewer TG + alert
                    # near-SL menampilkan posisi hantu).
                    try:
                        # [DIAG 07/10] jejak posisi terakhir sebelum dihapus (post-mortem)
                        try:
                            if st.strategy_pos:
                                st.last_closed_pos = dict(st.strategy_pos)
                                st.last_closed_ts = time.time()
                        except Exception:
                            pass
                        st.strategy_pos = None
                        save_token_state(st)
                    except Exception:
                        pass
                    engine_globals = globals()
                    engine_globals["_OPEN_BY_TOKEN"][token16] = max(0, engine_globals["_OPEN_BY_TOKEN"].get(token16, 1) - 1)
                    try:
                        _record_exit_for_cooldown(token16, outcome or 0.0)
                    except Exception:
                        pass
                    print(f"[{time.strftime('%H:%M')}] 🔴 [K85] SELL {meta.get('symbol', token16[:8])} "
                          f"@ ${live_px:.6g} | K85 real-time SL (intra-bar)")
                    _tg_send(f"🔴 [K85] SELL {meta.get('symbol', token16[:8])} @ ${live_px:.6g} | "
                             f"K85 real-time SL (intra-bar crash protection)")
        except Exception as _e:
            print(f"[{time.strftime('%H:%M')}] [K85] watch error: {str(_e)[:80]} — lanjut")
        if stop_event is not None and stop_event.is_set():
            return
        time.sleep(interval)


_K85_OPEN: dict = {}  # token16 -> {st, strat, meta, token_full} — diisi main loop


def _k85_fetch_price(token_full: str) -> float | None:
    """K85 — harga live cepat utk satu token (dexscreener, 1 call)."""
    if not token_full or len(token_full) != 42:
        return None
    try:
        import urllib.request, ssl as _ssl
        _ctx = _ssl.create_default_context()
        _ctx.check_hostname = False
        _ctx.verify_mode = _ssl.CERT_NONE
        url = f"https://api.dexscreener.com/latest/dex/tokens/{token_full}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        r = urllib.request.urlopen(req, timeout=10, context=_ctx)
        data = json.loads(r.read().decode("utf-8", "ignore"))
        pairs = data.get("pairs") or []
        for pr in pairs:
            if pr.get("chainId") == "robinhood":
                return float(pr.get("priceUsd") or 0) or None
        return None
    except Exception:
        return None


def run_forever(cfg: RegimeConfig | None = None) -> int:
    cfg = cfg or RegimeConfig()
    _journal_init()

    # K81-persist: restore _RECENT_EXITS dari journal (anti bypass cooldown setelah restart)
    try:
        import csv as _csv
        jpath = ROOT / "logs" / "regime_journal.csv"
        if jpath.exists():
            cutoff = time.time() - REENTRY_COOLDOWN_S - 3600  # buffer 1 jam
            with open(jpath, newline="", encoding="utf-8-sig") as fh:
                for row in _csv.DictReader(fh):
                    try:
                        if row.get("event_kind") != "SELL":
                            continue
                        ts = float(row.get("ts") or 0)
                        if ts < cutoff:
                            continue
                        tok16 = (row.get("token") or "")[:16]
                        out = float(row.get("outcome_pct") or 0.0)
                        if tok16:
                            _record_exit_for_cooldown(tok16, out, ts)
                    except (ValueError, TypeError):
                        continue
            print(f"K81-persist: {len(_RECENT_EXITS)} recent-exits di-restore dari journal")
    except Exception as _e:
        print(f"K81-persist gagal (non-fatal): {_e}")

    # universe dari major_dip universe (MAJOR) + collect watchlist MICRO/MID
    from major_dip.universe import discover_major_pools
    majors = discover_major_pools(cfg)
    universe = {u["token"]: {"symbol": u["symbol"], "pool": u["pair"]} for u in majors}
    # tambahkan watchlist trenches RH (MICRO/MID) dari CSV
    rh_dir = ROOT / "data" / "robinhood_pools"
    if rh_dir.exists():
        _bad_csv = 0
        for f in sorted(rh_dir.glob("*.csv")):
            tok = f.stem
            if not is_token_ident(tok):
                # K95: nama file = poolId V4 (0x+64) / bukan alamat 20-byte → bukan token
                _bad_csv += 1
                continue
            if tok not in universe:
                universe[tok] = {"symbol": tok[:8], "pool": tok}
        if _bad_csv:
            print(f"[start] K95: {_bad_csv} CSV di data/robinhood_pools/ DITOLAK "
                  f"(nama bukan alamat token 20-byte — poolId V4/alamat pool, bukan token)")

    print(f"Regime Engine v2 — {len(universe)} token | capital ${cfg.capital_usd:,.0f}/token")
    print("PAPER ONLY. Ctrl+C untuk stop.\n")

    strategies: dict[str, object] = {}
    regimes: dict[str, str] = {}
    _last_note: dict[str, str] = {}
    # K85: start real-time SL watch thread (daemon)
    import threading as _threading
    _k85_thread = _threading.Thread(target=_k85_watch_loop, args=(cfg,), daemon=True)
    _k85_thread.start()

    _fetch_gap_s = 12.0  # pacing engine 5 req/menit (budget dibagi dgn 2 trenches runners)
    # [C3 10/10] SHADOW harga on-chain: BACA-SAJA. Nol gate — hanya mengisi kolom
    # aditif jurnal (px_onchain/dev_*/onchain_*) + logs/regime_onchain_shadow.jsonl.
    # Fail-open: error apa pun tidak pernah menghentikan loop trading.
    global _SHADOW_ONCHAIN
    try:
        from .shadow_onchain import build_default_sampler
        _SHADOW_ONCHAIN = build_default_sampler(cfg)
        print(f"[C3] shadow on-chain {'AKTIF' if _SHADOW_ONCHAIN.enabled else 'nonaktif'}"
              f" — budget {_SHADOW_ONCHAIN.budget_s:.0f}s/siklus, ttl kolom "
              f"{_SHADOW_ONCHAIN.ttl_s:.0f}s, jsonl {_SHADOW_ONCHAIN.path}")
    except Exception as _e3:
        _SHADOW_ONCHAIN = None
        print(f"[C3] shadow on-chain MATI (non-fatal): {type(_e3).__name__}: {str(_e3)[:70]}")
    _discovered: set = set()  # token yang pernah dilihat discovery (anti duplikat)
    # K46-speed: tiered scan state
    _cycle_no = 0
    _rot_idx = 0
    _t_start = time.time()  # K94: umur proses → warmup watchdog starvasi lane D
    print(f"[start] K94 watchdog starvasi lane D aktif "
          f"(warmup {K94_WARMUP_S/3600:.0f}j, cycle>={K94_MIN_CYCLE}, "
          f"cov_min {K94_COV_MIN:.0%}, repeat {K94_REPEAT_S/3600:.0f}j, "
          f"window {K94_DAYS}d) — 0 proses baru, nempel di cycle")
    # K46c: fail counter per token (discovery mati → prune setelah 3 cycle gagal)
    _fail_count: dict = {}
    _disc_file = ROOT / "logs" / "regime_discovery.json"  # K48: hoist — line 1113
    # memakai _disc_file sebelum didefinisikan di 1119 → UnboundLocalError jika
    # file regen dulu (bar 1113-1115 nyelap via except, tapi garis 1119 tak jalan)
    try:
        _disc_data = json.loads(_disc_file.read_text(encoding="utf-8")) if _disc_file.exists() else {}
    except Exception:
        _disc_data = {}
    # K14 fix: persistenkan discovery antar-restart — tanpa ini 13 token
    # discovery (termasuk VLR dgn posisi terbuka) hilang dari universe saat
    # engine restart → SL/exit tidak pernah diproses (bug 02/09).
    if _disc_file.exists():
        try:
            _raw_disc = json.loads(_disc_file.read_text(encoding="utf-8"))
            _clean_disc, _dropped_disc = filter_token_idents(_raw_disc)  # K95
            for _tok, _meta in _clean_disc.items():
                if _tok not in universe:
                    universe[_tok] = _meta
                _discovered.add(_tok)
            print(f"[start] discovery persisten dimuat: {len(_discovered)} token")
            if _dropped_disc:
                _disc_file.write_text(json.dumps(_clean_disc, indent=0), encoding="utf-8")
                print(f"[start] K95: {len(_dropped_disc)} entri discovery dibuang "
                      f"(bukan alamat token 20-byte / pool-as-token) → file dibersihkan")
        except Exception as _e:
            print(f"[start] discovery file corrupt, diabaikan: {_e}")
    while True:
        _tok_i = 0  # reset per cycle (bug: counter meluber 50/45, 60/45)
        # K46-speed: refresh disc data (entry baru punya ts utk fast-lane)
        try:
            _disc_data = json.loads(_disc_file.read_text(encoding="utf-8")) if _disc_file.exists() else {}
        except Exception:
            pass
        # ── DISCOVERY Regime A (PDF bab 3-A): token baru <72j, 1 call/cycle ──
        for np in discover_new_pools(cfg):
            if np["token"] in universe or np["token"] in _discovered:
                continue
            universe[np["token"]] = {"symbol": np["symbol"], "pool": np["pool"]}
            _discovered.add(np["token"])
            # K14: persistenkan
            try:
                _persist = {}
                if _disc_file.exists():
                    _persist = json.loads(_disc_file.read_text(encoding="utf-8"))
                _persist[np["token"]] = {"symbol": np["symbol"], "pool": np["pool"], "ts": time.time()}
                _disc_file.write_text(json.dumps(_persist, indent=0), encoding="utf-8")
            except Exception as _e:
                print(f"[{time.strftime('%H:%M')}] discovery persist gagal: {_e}")
            print(f"[{time.strftime('%H:%M')}] 🔍 [DISCOVERY] token baru {np['symbol']} "
                  f"(umur {np['age_h']}j) masuk radar → Regime A kandidat")
        # K46-speed: TIERED SCAN — FAST lane (posisi terbuka + kandidat baru <24j) tiap
        # cycle; SLOW lane (token lama tanpa posisi) 1x per 4 cycle (~1 jam). Bars 4h
        # tidak berubah lebih cepat dari itu — scan per 15 mnt = 9 call buang-buangan.
        _cycle_no += 1
        _fast, _slow = [], []
        for token, meta in universe.items():
            _strat = strategies.get(token)
            _has_pos = _strat is not None and getattr(_strat, "pos", None) is not None
            # K46b: cycle-1 fallback — state file punya strategy_pos tapi strategi belum
            # di-restore (restore per-token saat fetch) → tetap FAST lane (proteksi live-exit)
            if not _has_pos and _cycle_no == 1:
                _prev0 = load_token_state(token)
                if _prev0 is not None and (getattr(_prev0, "strategy_pos", None)
                                           or getattr(_prev0, "shadow_pos", None)):
                    _has_pos = True
            # [A 07/10] lane shadow: token dgn posisi shadow wajib ikut FAST lane
            # (bar-nya harus fresh supaya exit shadow tidak telat berhari-hari)
            if not _has_pos and token[:16] in _SHADOW_TOKENS:
                _has_pos = True
            _d = _disc_data.get(token) or {}
            _age_h = (time.time() - float(_d.get("ts") or 0)) / 3600 if _d.get("ts") else 999.0
            if _has_pos or _age_h < 24.0:
                _fast.append((token, meta))
            else:
                _slow.append((token, meta))
        # K46-speed rotasi: cycle-1 per 4 = FULL sweep; sisanya fast + sebagian slow
        # (rotasi round-robin dgn _rot_idx agar semua slow tetap ter-scan tiap ~1 jam)
        if _cycle_no % 4 == 1:
            scan_order = _fast + _slow
            _rot_idx = 0
        else:
            _chunk = _slow[_rot_idx:_rot_idx + max(1, len(_slow) // 3)]
            _rot_idx = (_rot_idx + len(_chunk)) % max(1, len(_slow)) if _slow else 0
            scan_order = _fast + _chunk
        print(f"[{time.strftime('%H:%M')}] scan tiered: fast={len(_fast)} slow={len(_slow)} "
              f"(proses {len(scan_order)})")
        for token, meta in scan_order:
            try:
                prev = load_token_state(token)
                st = fetch_token_state(cfg, token, meta["symbol"], meta["pool"], prev)
                if st is None:
                    # K34: token dgn POSISI TERBUKA tidak boleh di-skip saat fetch
                    # gagal — kasus 0xd2638a: DEAD sejak 02/09, liq \$4K, 0 pairs
                    # live → skip tiap cycle → posisi zombie tidak pernah di-exit.
                    # Fallback: jalankan dgn prev state (bars lama, live px None →
                    # live-check off, bar-based exit tetap jalan).
                    if prev is not None and getattr(prev, "strategy_pos", None):
                        st = prev
                        print(f"[{time.strftime('%H:%M')}] {meta['symbol']}: fetch gagal "
                              f"— fallback prev state (posisi terbuka, exit-only)")
                    else:
                        # K46c: hitung kegagalan beruntun; >=3 → prune dari universe
                        # (discovery mati tak berpasangan menumpuk: 30/98 [SM] dead — buang
                        #  pacing 12s + log spam tiap cycle untuk token yang tak akan hidup)
                        _fail_count[token] = _fail_count.get(token, 0) + 1
                        if _fail_count[token] >= 3:
                            universe.pop(token, None)
                            _fail_count.pop(token, None)
                            try:
                                _pd = json.loads(_disc_file.read_text(encoding="utf-8")) if _disc_file.exists() else {}
                                _pd.pop(token, None)
                                _disc_file.write_text(json.dumps(_pd, indent=0), encoding="utf-8")
                            except Exception:
                                pass
                            print(f"[{time.strftime('%H:%M')}] 🧹 [K46c] {meta['symbol']}: "
                                  f"pruned dari universe (3x fetch gagal, tanpa posisi)")
                        else:
                            print(f"[{time.strftime('%H:%M')}] {meta['symbol']}: fetch gagal — skip "
                                  f"({_fail_count[token]}/3)")
                        time.sleep(_fetch_gap_s)
                        continue
                _fail_count.pop(token, None)  # K46c: sukses → reset
                time.sleep(_fetch_gap_s)

                new_regime = classify(st, cfg)
                old_regime = regimes.get(token, new_regime)

                # regime change → handover eksplisit (K4 fix)
                if token in strategies and strategies[token] is not None and old_regime != new_regime:
                    from regime.base import ExitOnlyStrategy
                    if getattr(strategies[token], "pos", None) is not None:
                        # posisi TERBUKA: tidak di-re-interpretasi oleh strategi regime
                        # baru (param SL/TP/trail FROZEN dari entry). Dipindah ke
                        # ExitOnlyStrategy sampai exit — fix K4 (sebelumnya strategy
                        # lama tetap hidup & entry dgn param regime lama).
                        old = strategies[token]
                        ex = ExitOnlyStrategy(cfg, token, meta["symbol"], cfg.capital_usd)
                        ex.pos = old.pos
                        ex.regime = new_regime
                        strategies[token] = ex
                        print(f"[{time.strftime('%H:%M')}] 🔀 [state] posisi {meta['symbol']} "
                              f"({old_regime}→{new_regime}) dibawa exit-only (param asal dipertahankan)")
                    else:
                        # tanpa posisi: strategy FRESH utk regime baru + warm-up replay
                        strategies[token] = _new_strategy_warmed(new_regime, cfg, st)
                    _tg_send(f"🔀 [REGIME] {meta['symbol']}: {old_regime} → {new_regime}")
                    _journal_write(token, meta["symbol"], new_regime,
                                   Event(kind="NOTE", price=st.bars_4h[-1][4],
                                         msg=f"regime change {old_regime}→{new_regime}"))
                regimes[token] = new_regime

                # strategy instance per token (persist antar cycle via pos di memory)
                if token not in strategies or strategies[token] is None:
                    strat_new = None
                    # posisi yang di-restore → ExitOnlyStrategy (param asal frozen),
                    # TIDAK di-re-interpretasi oleh strategi regime saat ini (K5 fix:
                    # restore B trailing pos ke PostPump → TypeError tp_px None).
                    _sp_src = (getattr(st, "strategy_pos", None)
                               or getattr(st, "shadow_pos", None))
                    if _sp_src:
                        from regime.base import ExitOnlyStrategy, OpenPosition
                        try:
                            _sp = _sp_src
                            if getattr(st, "shadow_pos", None):
                                _SHADOW_TOKENS.add(token[:16])   # [A] pulihkan lane shadow
                            # K22 fix — sanitizer restore: field None (hasil crash sebelum
                            # persist / state korup) → default aman, bukan crash tiap cycle
                            # (kasus 0xbf3bb8: '>=' float vs None berulang).
                            if _sp.get("sl_px") is None:
                                _sp["sl_px"] = float(_sp.get("price") or 0) * 0.85
                            if _sp.get("trail_peak") is None:
                                _sp["trail_peak"] = float(_sp.get("price") or 0)
                            if _sp.get("bars") is None:
                                _sp["bars"] = 0
                            if _sp.get("max_bars") is None:
                                _sp["max_bars"] = 42
                            if _sp.get("mfe_pct") is None:
                                _sp["mfe_pct"] = 0.0
                            if _sp.get("mfe_bars") is None:
                                _sp["mfe_bars"] = 0
                            # FIX 07/10: field baru (anti hitung-per-sweep) — default aman
                            if _sp.get("last_bar_ts") is None:
                                _sp["last_bar_ts"] = 0.0
                            strat_new = ExitOnlyStrategy(cfg, st.token, st.symbol, cfg.capital_usd)
                            # filter key tak dikenal → OpenPosition(**) tidak TypeError
                            # (dulu: satu field asing = posisi hilang total saat restore)
                            from dataclasses import fields as _dcf
                            _ok = {f.name for f in _dcf(OpenPosition)}
                            strat_new.pos = OpenPosition(**{k: v for k, v in _sp.items() if k in _ok})
                            strat_new.regime = st.strategy_regime or new_regime
                            print(f"[{time.strftime('%H:%M')}] [state] posisi {meta['symbol']} di-restore "
                                  f"(entry ${strat_new.pos.price:.6f}, {st.strategy_regime})")
                        except Exception as e:
                            print(f"[{time.strftime('%H:%M')}] [state] gagal restore pos {meta['symbol']}: {e}")
                            strat_new = None
                    else:
                        # fresh strategy utk regime + WARM-UP REPLAY (lesson trenches)
                        strat_new = _new_strategy_warmed(new_regime, cfg, st)
                        # K22 fix — anti double-entry: journal menunjukkan BUY belum
                        # tertutup SELL (posisi masih hidup menurut pembukuan, tapi
                        # strategy_pos hilang dr state — kasus FAMI 03/09: BUY dobel,
                        # posisi pertama leak $1.000). Jangan entry sampai seimbang.
                        try:
                            with open(JOURNAL, encoding="utf-8-sig", errors="ignore") as _fj:
                                _pev = [rj for rj in csv.DictReader(_fj)
                                        if rj.get("token") == token[:16]
                                        and rj.get("event_kind") in ("BUY", "SELL")]
                            _nb = sum(1 for rj in _pev if rj["event_kind"] == "BUY")
                            _ns = sum(1 for rj in _pev if rj["event_kind"] == "SELL")
                            if _nb > _ns:
                                print(f"[{time.strftime('%H:%M')}] [K22] {meta['symbol']}: journal "
                                      f"unbalanced ({_nb} BUY vs {_ns} SELL) — entry fresh DITAHAN "
                                      f"(posisi lama belum tertutup, anti double-entry)")
                                strat_new = None
                        except Exception:
                            pass  # journal tidak terbaca → jangan blok entry
                    strategies[token] = strat_new
                strat = strategies[token]
                if strat is None:
                    continue

                # feed bar terakhir (bar tertutup terbaru) — keputusan live yang dijurnal
                if not st.bars_4h:
                    continue
                from .state import Bar4H
                _last_bar = st.bars_4h[-1]
                # [FIX55 08/10] GATE: bar BASI (ts > 6 jam) tak boleh memicu exit posisi.
                # Bukti audit: 14/312 SELL dipicu bar DI LUAR jendela posisi (mfe_out cocok
                # mfe_rec; ex 0x724a16: bar 1790697600 +229% vs MFE 48,6 → fill +1,10%,
                # label "TP +40%"). Sumber basi: fallback prev (engine.py:1368), bar_src
                # gmgn (skala beda), gecko basi. Bar fresh umurnya 0-4 jam + siklus 1 jam.
                if strat.pos is not None and (time.time() - float(_last_bar[0])) > 6 * 3600:
                    # [FIX55c 08/10] bar BASI: jalur bar dilewati (cegah trigger phantom dari
                    # bar di luar jendela posisi), TAPI posisi TIDAK dibekukan — pakai monitor
                    # live-exit K13/K30b (SL tanpa konfirmasi; TP/trail konfirmasi 2 cycle).
                    try:
                        if getattr(st, "_stale_note_ts", None) != _last_bar[0]:
                            st._stale_note_ts = _last_bar[0]
                            _journal_write(
                                st.token, getattr(st, "symbol", ""),
                                getattr(st, "regime", "") or strat.__class__.__name__,
                                Event(kind="NOTE", price=float(_last_bar[4] or 0),
                                      msg=("[FIX55] exit bar-based dilewati (bar basi %.1fj, "
                                           "bar_ts %d) → monitor live K13 dipakai"
                                           % ((time.time() - float(_last_bar[0])) / 3600.0,
                                              int(_last_bar[0])))))
                    except Exception:
                        pass
                    try:
                        if (getattr(st, "_live_px", None)
                                and not getattr(st, "_unit_mismatch", False)):
                            _ev_live = _live_sl_exit(st, strat, st._live_px)
                            if _ev_live is not None:
                                strat.pos = None
                                _journal_write(st.token, getattr(st, "symbol", ""),
                                               getattr(st, "regime", "")
                                               or strat.__class__.__name__, _ev_live)
                                print("[FIX55c] %s: exit LIVE saat bar basi — %s"
                                      % (getattr(st, "symbol", "?"),
                                         str(getattr(_ev_live, "msg", ""))[:70]))
                    except Exception:
                        pass
                    continue
                if any(v is None for v in _last_bar[:5]):
                    continue  # bar korup (field None dari fetch) — skip, jangan crash
                bar = Bar4H(*_last_bar)
                # [DIAG 07/10] snapshot posisi SEBELUM manajemen exit — basis tp/price
                # tidak bisa dipulihkan dari data dingin (strategy_pos dihapus saat close).
                try:
                    from dataclasses import asdict as _asdict
                    _pos_pre_d = (dict(_asdict(strat.pos))
                                  if getattr(strat, "pos", None) is not None else None)
                except Exception:
                    _pos_pre_d = None
                # K89: perbarui mcap live utk gate entry C (state selalu fresh per cycle)
                if hasattr(strat, "_live_mcap_usd"):
                    strat._live_mcap_usd = st.mcap_usd or 0.0
                ev = strat.on_bar(bar)
                # [C3 10/10] SHADOW on-chain: sampel harga pool dari NODE sebelum
                # baris jurnal siklus ini ditulis (posisi terbuka / event BUY-SELL)
                # → kolom px_onchain/dev_*/onchain_* fresh, bukan sisa siklus lalu.
                # BACA-SAJA: nol pengaruh ke keputusan ENTRY/EXIT/SL/TP/trail.
                _c3_sample(token, meta, st, ev=ev, cycle=_cycle_no)
                # [a 07/10] persist penanda bar gate ENTRY (demand_d/absorb_*) ke state:
                # tanpa ini gate "n bar" reset ke 0 tiap restart engine (WARN PERSIST).
                try:
                    st.gate_ts = dict(strat.__dict__.get("_gate_ts") or {})
                except Exception:
                    pass
                _ev_src = "bar"  # [DIAG-L2 07/10] asal trigger exit: bar vs live_sl

                # K13/K30b: live-exit monitor (SL tanpa konfirmasi; TP/trail
                # wajib konfirmasi 2 cycle anti-spike). K29: unit mismatch →
                # skip (lintas satuan).
                if (ev is None and strat.pos is not None
                        and getattr(st, "_live_px", None)
                        and not getattr(st, "_unit_mismatch", False)):
                    ev_sl = _live_sl_exit(st, strat, st._live_px)
                    if ev_sl is not None:
                        ev = ev_sl
                        strat.pos = None
                        _ev_src = "live_sl"
                # [DIAG-L2 07/10] harga keputusan SEBELUM K13b menimpa — memisahkan
                # "trigger sah, fill jujur" dari "fill mengarang harga" (audit basis).
                _ev_raw_px = getattr(ev, "price", None) if ev is not None else None
                _ev_raw_pct = getattr(ev, "outcome_pct", None) if ev is not None else None
                # K13b: SELL bar-based → ganti harga jurnal dgn harga LIVE asli.
                # outcome dihitung ulang vs entry price asli (pos.price sebelum reset).
                if ev and ev.kind == "SELL" and getattr(st, "_live_px", None):
                    try:
                        _entry_px = (strat.pos.price if getattr(strat, "pos", None)
                                     else None)
                        # entry asli: state strategy_pos → fallback journal BUY terakhir
                        # (ev.price = harga exit, BUKAN entry — tidak boleh dipakai)
                        if _entry_px is None and st.strategy_pos:
                            _entry_px = st.strategy_pos.get("price")
                        if _entry_px is None:
                            try:
                                with open(JOURNAL, encoding="utf-8-sig", errors="ignore") as _fj:
                                    _pj = [rj for rj in csv.DictReader(_fj)
                                           if rj.get("token") == st.token[:16]
                                           and rj.get("event_kind") == "BUY"]
                                if _pj:
                                    _entry_px = float(_pj[-1]["price"])
                            except Exception:
                                pass
                        # K92b: sanity live px saat SELL — feed junk (REVENUE
                        # 705918%, NUTFLEX -69% dianulir) dianulir di sini.
                        if _entry_px and st._live_px:
                            # K92b2 [09/10] — guard dijadikan fungsi murni
                            # (_k92b_exit_px) supaya tes meng-cover KODE ASLI,
                            # bukan replika logika. Bar-fallback pun diperiksa:
                            # live & bar sama-sama junk → outcome 0% + SUSPECT
                            # (kasus 0x385f4f 12:56: jurnal +$235.154 phantom).
                            _ev_px, _ev_pct, _tag, _det = _k92b_exit_px(
                                _entry_px, st._live_px, _last_bar[4])
                            ev.price = _ev_px
                            ev.outcome_pct = _ev_pct
                            if _tag == "bar":
                                ev.msg = (f"{ev.msg} [K92b live-px junk "
                                          f"{_det:.0f}x → bar fallback]")
                                ev.ctx["k92b_live_px_rejected"] = _det
                            elif _tag == "suspect":
                                ev.msg = (f"{ev.msg} [K92b2 bar-junk "
                                          f"{_det:.1f}x → outcome DINOLKAN (SUSPECT)]")
                                ev.ctx["k92b_bar_junk_rejected"] = _det
                            else:
                                # [label 07/10] msg tetap nominal, jadi sebutkan fill-nya:
                                # "TP +40% [fill +0.3% vs label +40.0%]" (bukan anomali lagi).
                                ev.msg = _fill_label(ev.msg, ev.outcome_pct, _ev_raw_pct)
                            # K54c: usd harus ikut outcome final — sebelumnya usd
                            # tetap dihitung dari harga BAR (usd = capital × bar-outcome),
                            # sementara outcome_pct di-overwrite dgn live → kolom usd
                            # jurnal tidak konsisten dgn outcome (66/219 SELL mismatch).
                            ev.usd = cfg.capital_usd * ev.outcome_pct / 100
                    except Exception:
                        pass

                # [B2 09/10] Jaring TERAKHIR unit: jalur exit tanpa `_live_px`
                # (bar-based / lane shadow) tak pernah lewat _k92b_exit_px → px junk
                # bisa lolos ke jurnal utama DAN regime_shadow_journal.csv (CREORA
                # -99,98%). Idempotent: px wajar = tidak diubah.
                if (ev is not None and ev.kind == "SELL"
                        and not (ev.ctx or {}).get("k92b_live_px_rejected")
                        and not (ev.ctx or {}).get("k92b_bar_junk_rejected")):
                    try:
                        _e2 = (getattr(getattr(strat, "pos", None), "price", None)
                               or (st.strategy_pos or {}).get("price"))
                        if not _e2:
                            try:
                                _e2 = locals()["_entry_px"]      # dari blok K13b di atas
                            except KeyError:
                                _e2 = None
                        _px2, _pct2, _tag2, _det2 = _exit_unit_net(
                            _e2, ev.price, _last_bar[4] if _last_bar else None)
                        if _tag2 == "bar":
                            ev.price = _px2
                            ev.outcome_pct = _pct2
                            ev.usd = cfg.capital_usd * _pct2 / 100
                            ev.msg = f"{ev.msg} [B2 net px unit junk {_det2:.1f}x → bar fallback]"
                            ev.ctx["b2_unit_rejected"] = _det2
                        elif _tag2 == "suspect":
                            ev.price = _px2
                            ev.outcome_pct = 0.0
                            ev.usd = 0.0
                            ev.msg = (f"{ev.msg} [B2 net bar-junk {_det2:.1f}x → "
                                      f"outcome DINOLKAN (SUSPECT)]")
                            ev.ctx["b2_unit_junk_rejected"] = _det2
                    except Exception:
                        pass

                # [DIAG 07/10] catat diagnosa exit (aditif; hanya tulis CSV sendiri).
                # Menjawab: label TP vs bar yang menyentuh level, dan harga mana
                # yang akhirnya masuk jurnal (tp_px bar atau _live_px K13b).
                if ev and ev.kind == "SELL":
                    try:
                        from .exit_diag import log_exit as _diag_exit
                        _diag_exit(ev=ev, st=st,
                                   pos_dict=(_pos_pre_d or (st.strategy_pos or None)),
                                   bar=_last_bar,
                                   entry_px_used=locals().get("_entry_px"),
                                   live_px=getattr(st, "_live_px", None),
                                   ev_price_raw=_ev_raw_px, ev_pct_raw=_ev_raw_pct,
                                   ev_src=_ev_src)
                    except Exception as _de:
                        print(f"[{time.strftime('%H:%M')}] [diag] exit-log gagal: {str(_de)[:60]}")

                if ev:
                    # anti-spam: NOTE SKIP entry hanya journal (tanpa Telegram) + dedup per token
                    is_skip_note = (ev.kind == "NOTE" and "SKIP entry" in ev.msg)
                    if is_skip_note:
                        if _last_note.get(token) == ev.msg:
                            time.sleep(_fetch_gap_s)
                            continue  # duplikat persis → abaikan total
                        _last_note[token] = ev.msg
                    # (usd dihitung di _journal_write dari ev.usd — var lokal di sini
                    #  unused, dihapus pasca-audit K48; tidak ada perubahan perilaku)
                    # konteks evaluasi parameter (holders delta + vol ratio dari TokenState)
                    hh = st.holders_history or []
                    h_delta = (hh[-1] - hh[-3]) if len(hh) >= 3 else None
                    ctx = dict(getattr(ev, "ctx", {}) or {})
                    if h_delta is not None:
                        ctx["holders_delta"] = h_delta
                    if len(st.bars_4h) >= 9:
                        rec = [b[5] for b in st.bars_4h[-3:]]
                        pri = [b[5] for b in st.bars_4h[-9:-3]]
                        if pri and sum(pri):
                            ctx["vol_ratio"] = round(sum(rec) / len(rec) / (sum(pri) / len(pri)), 2)
                    ctx.setdefault("mcap_usd", round(st.mcap_usd))
                    # all-in cost estimasi (kajian O2): entry saat BUY, exit saat SELL
                    if ev.kind == "BUY":
                        ec = estimate_cost_pct(cfg.capital_usd, st.liquidity_usd)
                        ctx["entry_cost_pct"] = round(ec, 2)
                        if strat.pos is not None:
                            strat.pos.entry_cost_pct = ec
                    elif ev.kind == "SELL":
                        xc = estimate_cost_pct(
                            cfg.capital_usd * (1 + ev.outcome_pct / 100), st.liquidity_usd)
                        ctx["exit_cost_pct"] = round(xc, 2)
                    # K51: perilaku on-chain SELAMA posisi (utk kajian TP exit):
                    # holders & liq & vol snapshot saat SELL + delta vs entry.
                    # Sumber: holders_history/liq_history (11 titik/cycle di state)
                    # + vol_ratio dari bar window (dihitung di atas utk semua event).
                    if ev.kind == "SELL":
                        hh51 = st.holders_history or []
                        if hh51:
                            ctx["holders_at_exit"] = hh51[-1]
                        lh51 = st.liq_history or []
                        if lh51 and len(lh51) >= 2 and lh51[0]:
                            ctx["liq_ratio_exit"] = round(lh51[-1] / lh51[0], 2)
                        if ev.ctx.get("bars_to_mfe") is not None:
                            ctx.setdefault("bars_to_mfe", ev.ctx["bars_to_mfe"])
                    # K9 fix: bar 4h stale → tolak entry baru (data tidak sehat)
                    if ev.kind == "BUY":
                        # K33: dev-stats (creator rug-history) + estimasi price impact
                        _ds = getattr(st, "_dev_stats", None) or {}
                        if _ds:
                            ctx["dev_launch_count"] = _ds.get("dev_launch_count")
                            ctx["dev_twitter_tokens"] = _ds.get("dev_twitter_tokens")
                            ctx["dev_creator_status"] = _ds.get("dev_creator_status")
                        try:
                            _liq = float(st.liquidity_usd or 0)
                            if _liq > 0 and float(ev.usd or 0) > 0:
                                ctx["est_price_impact_pct"] = round(
                                    float(ev.usd) / (_liq * 2) * 100, 2)
                        except Exception:
                            pass
                        gated9 = _apply_stale_bar_gate(ev, st)
                        if gated9.kind == "NOTE":
                            ev = gated9
                            is_skip_note = True
                            _last_note[token] = ev.msg
                            if strat.pos is not None:
                                strat.pos = None
                    # K9b fix: harga live vs bar deviasi besar → kline tidak sinkron
                    if ev.kind == "BUY":
                        gated9b = _apply_live_dev_gate(ev, st)
                        if gated9b.kind == "NOTE":
                            ev = gated9b
                            is_skip_note = True
                            _last_note[token] = ev.msg
                            if strat.pos is not None:
                                strat.pos = None
                    # K96 (06/10): harga entry vs harga token independen (GMGN).
                    # Kasus 0x385f4f: bar/live px = satuan quote pool (AMC $2.78)
                    # vs token $0.0175 → SL live palsu -99,37% ($-993,74).
                    if ev.kind == "BUY":
                        gated96 = _apply_k96_token_px_gate(ev, st, token_full=token)
                        if gated96.kind == "NOTE":
                            ev = gated96
                            is_skip_note = True
                            _last_note[token] = ev.msg
                            if strat.pos is not None:
                                strat.pos = None
                    # K97 / [C] 07/10: basis entry vs harga PASAR (pool bot, DexScreener).
                    # Shadow default → entry jalan, keputusan dicatat (regime_entry_gate.csv).
                    if ev.kind == "BUY":
                        gated97 = _apply_entry_basis_gate(ev, st, cfg, token_full=token)
                        if gated97.kind == "NOTE":
                            ev = gated97
                            is_skip_note = True
                            _last_note[token] = ev.msg
                            if strat.pos is not None:
                                strat.pos = None
                    # K23 fix: B quality gate (mcap mikro / volume menurun)
                    if ev.kind == "BUY" and new_regime == "B_MOMENTUM":
                        _vr = ctx.get("vol_ratio")
                        gated_bq = _apply_b_quality_gate(ev, st.mcap_usd, _vr)
                        if gated_bq.kind == "NOTE":
                            ev = gated_bq
                            is_skip_note = True
                            _last_note[token] = ev.msg
                            if strat.pos is not None:
                                strat.pos = None
                    # K11(ii) fix: market dump → pause entry baru semua regime
                    if ev.kind == "BUY":
                        gated_mkt = _apply_market_gate(ev, _fetch_market_state())
                        if gated_mkt.kind == "NOTE":
                            ev = gated_mkt
                            is_skip_note = True
                            _last_note[token] = ev.msg
                            if strat.pos is not None:
                                strat.pos = None
                    # K11(i) fix: re-entry D cooldown pasca-exit minus
                    if ev.kind == "BUY":
                        gated_cd = _apply_cooldown_d_gate(ev, token[:16])
                        if gated_cd.kind == "NOTE":
                            ev = gated_cd
                            is_skip_note = True
                            _last_note[token] = ev.msg
                            if strat.pos is not None:
                                strat.pos = None
                    # K91 fix: D quality gate (vol_ratio lemah / jam malam)
                    if ev.kind == "BUY":
                        gated_dq = _apply_d_quality_gate(ev, ctx.get("vol_ratio"))
                        if gated_dq.kind == "NOTE":
                            ev = gated_dq
                            is_skip_note = True
                            _last_note[token] = ev.msg
                            if strat.pos is not None:
                                strat.pos = None
                    # K92 fix: C night gate (jam malam 22-07)
                    if ev.kind == "BUY":
                        gated_cn = _apply_c_night_gate(ev)
                        if gated_cn.kind == "NOTE":
                            ev = gated_cn
                            is_skip_note = True
                            _last_note[token] = ev.msg
                            if strat.pos is not None:
                                strat.pos = None
                    # K84 fix: GMGN security gate (honeypot/top10/bundler/rug)
                    if ev.kind == "BUY":
                        gated_k84 = _apply_gmgn_security_gate(ev, token[:16], token)
                        if gated_k84.kind == "NOTE":
                            ev = gated_k84
                            is_skip_note = True
                            _last_note[token] = ev.msg
                            if strat.pos is not None:
                                strat.pos = None
                    # K81 fix: global re-entry cooldown semua regime (24j)
                    if ev.kind == "BUY":
                        gated_k81 = _apply_global_reentry_gate(ev, token[:16])
                        if gated_k81.kind == "NOTE":
                            ev = gated_k81
                            is_skip_note = True
                            _last_note[token] = ev.msg
                            if strat.pos is not None:
                                strat.pos = None
                    # K82 fix: max open positions gate (config.max_open_positions)
                    if ev.kind == "BUY":
                        gated_mo = _apply_max_open_gate(
                            ev, _open_positions_count(), max_open=_risk_max_open())
                        if gated_mo.kind == "NOTE":
                            ev = gated_mo
                            is_skip_note = True
                            _last_note[token] = ev.msg
                            if strat.pos is not None:
                                strat.pos = None
                    # K26 fix: D entry cap (round >=3 = -$1.383 beruntun)
                    if ev.kind == "BUY" and ev.regime == "D_MIGRATED":
                        gated_dcap = _apply_d_entry_cap_gate(ev, token[:16])
                        if gated_dcap.kind == "NOTE":
                            ev = gated_dcap
                            is_skip_note = True
                            _last_note[token] = ev.msg
                            if strat.pos is not None:
                                strat.pos = None
                    # K37: C fomo-holders gate (Δholders >150 = beli top fomo)
                    if ev.kind == "BUY":
                        gated37 = _apply_c_fomo_gate(ev, ctx.get("holders_delta"))
                        if gated37.kind == "NOTE":
                            ev = gated37
                            is_skip_note = True
                            _last_note[token] = ev.msg
                            if strat.pos is not None:
                                strat.pos = None
                    # K90: C quality gate (mcap≥$1M + Δholders>0 — backtest K90)
                    if ev.kind == "BUY" and ev.regime == "C_POSTPUMP":
                        gated_q = _apply_c_quality_gate(ev, st.mcap_usd,
                                                        ctx.get("holders_delta"))
                        if gated_q.kind == "NOTE":
                            ev = gated_q
                            is_skip_note = True
                            _last_note[token] = ev.msg
                            if strat.pos is not None:
                                strat.pos = None
                    # K7 fix: liquidity < min → tolak entry (zombie pool prevention)
                    if ev.kind == "BUY":
                        gated = _apply_liq_gate(ev, st.liquidity_usd, cfg.min_liquidity_usd,
                                                trade_usd=float(ev.usd or 0),
                                                max_impact_pct=cfg.max_impact_pct)
                        if gated.kind == "NOTE":
                            ev = gated
                            is_skip_note = True
                            _last_note[token] = ev.msg  # dedup antar-cycle (anti spam NOTE)
                            # batalkan posisi yg sudah dibuat strategi (entry tidak jadi)
                            if strat.pos is not None:
                                strat.pos = None
                    # K6a: merge strategi-ctx (retrace_pct, mcap_class, absorb) + engine-ctx
                    # (dulu: menimpa → retrace_pct hilang dari journal)
                    _merged = dict(getattr(ev, "ctx", {}) or {})
                    _merged.update(ctx)
                    ctx = _merged
                    ev.ctx = ctx
                    # [A 07/10] LANE SHADOW C: entry C yang lolos SEMUA gate tidak dieksekusi,
                    # dipindah ke lane shadow (state.shadow_pos + jurnal terpisah).
                    _sh_new = False
                    if (ev.kind == "BUY" and new_regime == "C_POSTPUMP"
                            and getattr(cfg, "c_entry_disabled", False)
                            and getattr(strat, "pos", None) is not None):
                        try:
                            from dataclasses import asdict as _ad
                            st.shadow_pos = dict(_ad(strat.pos))
                            _SHADOW_TOKENS.add(token[:16])
                            _sh_new = True
                        except Exception as _e:
                            print("[shadow] GAGAL daftar:", str(_e)[:70], flush=True)
                    _sh_on = bool(getattr(st, "shadow_pos", None))
                    if _sh_on:
                        _shadow_journal_write(token, meta["symbol"], new_regime, ev, ctx=ctx, cfg=cfg)
                    if _sh_new:
                        _tg_send(f"👻 [SHADOW C] BUY {meta['symbol']} @ ${ev.price:.6f} — {ev.msg[:55]}")
                        print(f"[{time.strftime('%H:%M')}] 👻 [SHADOW] {meta['symbol']} entry C ditahan")
                        ev = Event(kind="NOTE", price=ev.price, regime=ev.regime,
                                   msg="[A] entry C ditahan → lane shadow (ledger eksekusi bersih)")
                        is_skip_note = True
                    elif _sh_on and ev.kind == "SELL":
                        st.shadow_pos = None
                        _SHADOW_TOKENS.discard(token[:16])
                        _tg_send(f"👻 [SHADOW C] SELL {meta['symbol']} {ev.outcome_pct:+.2f}% "
                                 f"({ev.usd:+.0f}$) — {ev.msg[:40]}")
                        # jangan kirim pesan "trade nyata" utk exit shadow (sudah di atas)
                        is_skip_note = True
                    if not _sh_on:
                        _journal_write(token, meta["symbol"], new_regime, ev, ctx=ctx, cfg=cfg)
                    # K85: register open position utk real-time SL watch (BUKAN lane shadow)
                    if ev.kind == "BUY" and not _sh_on:
                        _K85_OPEN[token[:16]] = {"st": st, "strat": strat,
                                                 "meta": meta, "token_full": token}
                    elif ev.kind == "SELL":
                        _K85_OPEN.pop(token[:16], None)
                    # K11(i): catat exit utk cooldown re-entry D (BUKAN lane shadow —
                    # exit shadow tidak boleh memblokir entry nyata)
                    if ev.kind == "SELL" and ev.outcome_pct is not None and not _sh_on:
                        _record_exit_for_cooldown(token[:16], ev.outcome_pct)
                    emoji = "🟢" if ev.kind == "BUY" else ("🔴" if ev.kind == "SELL" else "ℹ️")
                    if not is_skip_note:  # SKIP entry = journal only, tanpa Telegram
                        _tg_send(f"{emoji} [{new_regime}] {ev.kind} {meta['symbol']} @ ${ev.price:.6f} | "
                                 f"{ev.msg}")
                    print(f"[{time.strftime('%H:%M')}] {emoji} [{new_regime}] {ev.kind} "
                          f"{meta['symbol']} @ ${ev.price:.6f} | {ev.msg}")

                # persist posisi strategy (anti-hilang saat restart — lesson trenches)
                strat_obj = strategies.get(token)
                # [A 07/10] posisi SHADOW tidak ditulis ke strategy_pos (lane terpisah:
                # sudah tersimpan di st.shadow_pos) — cegah tool/health lama melihatnya
                # sebagai posisi nyata.
                if (strat_obj is not None and getattr(strat_obj, "pos", None)
                        and not getattr(st, "shadow_pos", None)):
                    from dataclasses import asdict
                    st.strategy_pos = asdict(strat_obj.pos)
                    st.strategy_regime = strat_obj.regime
                    # [DIAG 07/10] diagnosa basis entry (tp/price) — deteksi kelas K96
                    if ev is not None and ev.kind == "BUY":
                        try:
                            from .exit_diag import log_entry as _diag_entry
                            _diag_entry(ev=ev, st=st, pos=strat_obj.pos,
                                        regime=strat_obj.regime)
                        except Exception:
                            pass
                elif strat_obj is not None:
                    # [DIAG 07/10] simpan jejak posisi terakhir SEBELUM dihapus
                    try:
                        if st.strategy_pos:
                            st.last_closed_pos = dict(st.strategy_pos)
                            st.last_closed_ts = time.time()
                    except Exception:
                        pass
                    st.strategy_pos = None
                    # ExitOnlyStrategy sudah selesai (pos ditutup) → reset agar cycle
                    # berikutnya dibuat strategy fresh utk regime sekarang (K4 fix:
                    # jangan biarkan ExitOnly menganggur selamanya tanpa entry baru).
                    from regime.base import ExitOnlyStrategy as _EX
                    if isinstance(strat_obj, _EX):
                        strategies[token] = None
                save_token_state(st)
                # [C3 10/10] SHADOW on-chain #2: posisi terbuka yang tak punya event
                # di siklus ini tetap terverifikasi (dedup via has_fresh). Fail-open.
                _c3_sample(token, meta, st, cycle=_cycle_no)
                _tok_i += 1
                if _tok_i % 10 == 0:
                    print(f"[{time.strftime('%H:%M')}] ... {_tok_i}/{len(universe)} token diproses")
            except Exception as e:
                print(f"[{time.strftime('%H:%M')}] {meta.get('symbol','?')}: engine error {str(e)[:80]} — lanjut")
            time.sleep(_fetch_gap_s)
        # ringkasan cycle — supaya window console hidup & terpantau (anti "diam")
        n_ok = sum(1 for t, m in regimes.items())
        n_pos = sum(1 for s in strategies.values() if s is not None and getattr(s, "pos", None))
        print(f"[{time.strftime('%H:%M')}] cycle done | tracked={n_ok}/{len(universe)} "
              f"| posisi terbuka={n_pos} | next tick 60m")
        # K94 (05/10): watchdog starvasi lane D — nempel di proses ini (0 proses baru).
        try:
            _k94_tick(_cycle_no, _t_start, tokens=list(universe.keys()))
        except Exception as _e94:
            print(f"[{time.strftime('%H:%M')}] [K94] check gagal (fail-open): "
                  f"{str(_e94)[:80]}")
        # K28: smart-money flow discovery — 1 call gmgn-cli per cycle.
        # Token dgn SM net-buy besar (>= $300, >= 2 wallet, 6j) & belum di
        # universe → masuk radar (K10: discovery edge +26,7%).
        # PDF bab B: "smart wallets masih aktif" — dipakai sbg DISCOVERY,
        # bukan gate keras (PDF: jangan langsung percaya label smart money).
        try:
            _sm = _fetch_smartmoney_flow(
                "sol" if cfg.network == "solana" else cfg.network)
            _sm_added = 0
            for _s in _sm[:5]:  # top 5 per cycle
                if _s["token"] in universe or _s["token"] in _discovered:
                    continue
                universe[_s["token"]] = {"symbol": (_s["symbol"][:9] + "[SM]"),
                                         "pool": _s["token"]}
                _discovered.add(_s["token"])
                _sm_added += 1
                try:
                    _persist = {}
                    if _disc_file.exists():
                        _persist = json.loads(_disc_file.read_text(encoding="utf-8"))
                    _persist[_s["token"]] = {"symbol": (_s["symbol"][:9] + "[SM]"),
                                             "pool": _s["token"],
                                             "src": "smartmoney",
                                             "ts": time.time(),
                                             "net_usd": _s["net_usd"]}
                    _disc_file.write_text(json.dumps(_persist, indent=0),
                                          encoding="utf-8")
                except Exception:
                    pass
                _journal_write(_s["token"], _s["symbol"][:9] + "[SM]", "DISCOVERY",
                               Event(kind="NOTE", price=0.0,
                                     msg=f"DISCOVERY smart-money: net-buy "
                                         f"${_s['net_usd']:,} dari "
                                         f"{_s['wallets']} SM wallet (6j) — K28"))
                print(f"[{time.strftime('%H:%M')}] 🔍 [K28] DISCOVERY smart-money "
                      f"{_s['symbol']}[SM] net-buy ${_s['net_usd']:,} "
                      f"({_s['wallets']} SM wallet/6j) masuk radar")
            if _sm:
                print(f"[{time.strftime('%H:%M')}] [K28] SM flow: {len(_sm)} token "
                      f"lulus filter (added {_sm_added})")
        except Exception as _e:
            print(f"[{time.strftime('%H:%M')}] [K28] SM flow gagal (fail-open): "
                  f"{str(_e)[:80]}")
        # K38: whale-tape flow (robinhoodtrenches.com — tape fomo.family).
        # Whale accumulate bersama (net-buy besar, sells minim) → radar.
        # 1 call per cycle, publik tanpa key, fail-open.
        # K40: archetype layer — /api/traders → follow-list + tag arketipe.
        try:
            _arch = _fetch_trader_archetypes()
        except Exception:
            _arch = {}
        # K41: TradeCamel elite follow-list (hitRate>=55, closed>=15, pnl30d>0)
        try:
            _tc_elite = _fetch_tc_elite()
        except Exception:
            _tc_elite = {}
        try:
            _wt = _fetch_whale_tape_flow()
            _wt_added = 0
            for _s in _wt[:5]:
                if _s["token"] in universe or _s["token"] in _discovered:
                    continue
                universe[_s["token"]] = {"symbol": (_s["symbol"][:8] + "[W]"),
                                         "pool": _s["token"]}
                _discovered.add(_s["token"])
                _wt_added += 1
                try:
                    _persist = {}
                    if _disc_file.exists():
                        _persist = json.loads(_disc_file.read_text(encoding="utf-8"))
                    _persist[_s["token"]] = {"symbol": _s["symbol"][:8] + "[W]",
                                             "pool": _s["token"],
                                             "src": "whale-tape",
                                             "ts": time.time(),
                                             "net_usd": _s["net_usd"]}
                    _disc_file.write_text(json.dumps(_persist, indent=0),
                                          encoding="utf-8")
                except Exception:
                    pass
                # K40: siapa whale yang beli? arketipe menentukan bobot sinyal
                _arch_tags = []
                _sniper = False
                _arch_msg = ""
                try:
                    import urllib.request as _uu
                    _req2 = _uu.Request("https://robinhoodtrenches.com/api/tape",
                                        headers={"User-Agent": "Mozilla/5.0 (regime-engine)",
                                                 "Accept": "application/json"})
                    _tape2 = json.loads(_uu.urlopen(_req2, timeout=20).read())
                    _now2 = time.time()
                    _buyers = {(_t2.get("wallet") or "").lower()
                               for _t2 in _tape2
                               if (_t2.get("token") or "").lower() == _s["token"]
                               and _t2.get("side") == "buy"
                               and _now2 - float(_t2.get("ts") or 0) <= 6 * 3600}
                    for _wa in _buyers:
                        _a = _arch.get(_wa)
                        if _a:
                            _arch_tags.append(f"{_a['handle']}:{_a['archetype']}")
                            if _a["archetype"] == "SNIPER" and _a.get("follow"):
                                _sniper = True
                        # K41: TradeCamel elite — hitRate>=55 dgn pnl30d positif
                        _te = _tc_elite.get((_a['handle'] if _a else "").lower())
                        if _te:
                            _arch_tags.append(f"{_te['handle'][:10]}:elite "
                                              f"(hit{_te['hitRate']}%)")
                            _sniper = True
                    if _arch_tags:
                        _arch_msg = " [" + ", ".join(_arch_tags[:3]) + "]"
                except Exception:
                    pass
                _sig = "⚡SNIPER" if _sniper else "🐋"
                _journal_write(_s["token"], _s["symbol"][:8] + "[W]", "DISCOVERY",
                               Event(kind="NOTE", price=0.0,
                                     msg=f"DISCOVERY whale-tape: net-buy "
                                         f"${_s['net_usd']:,} ({_s['wallets']} whale, "
                                         f"sells ${_s['sells']:,}){_arch_msg} — K38/K40"))
                print(f"[{time.strftime('%H:%M')}] {_sig} [K38/K40] DISCOVERY whale-tape "
                      f"{_s['symbol']}[W] net-buy ${_s['net_usd']:,} "
                      f"({_s['wallets']} whale){_arch_msg} masuk radar")
            if _wt:
                print(f"[{time.strftime('%H:%M')}] [K38] whale-tape: {len(_wt)} token "
                      f"lulus filter (added {_wt_added})")
        except Exception as _e:
            print(f"[{time.strftime('%H:%M')}] [K38] whale-tape gagal (fail-open): "
                  f"{str(_e)[:80]}")
        # regenerate dashboard tiap akhir cycle (user request 01/09: dashboard selalu fresh)
        try:
            import subprocess, sys as _sys
            _gen = Path(__file__).resolve().parent.parent.parent / "tools" / "regime_dashboard.py"
            _r = subprocess.run([_sys.executable, str(_gen)], capture_output=True,
                                text=True, timeout=60)
            if _r.returncode == 0:
                print(f"[{time.strftime('%H:%M')}] dashboard regenerated")
            else:
                print(f"[{time.strftime('%H:%M')}] dashboard generate gagal: {_r.stderr.strip()[:100]}")
        except Exception as _e:
            print(f"[{time.strftime('%H:%M')}] dashboard error: {str(_e)[:80]} — lanjut")
        time.sleep(3600)  # classifier 60m (strategy bar tetap 4h; pacing 12s × 45 token = 9 menit/cycle)
