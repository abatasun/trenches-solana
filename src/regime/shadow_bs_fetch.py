# -*- coding: utf-8 -*-
"""shadow_bs_fetch.py — K140 (04/11): fetch buy/sell txns DexScreener utk posisi
BARU SAJA di-ENTRY (async, dipanggil cycle BERIKUTNYA dgn usia <90 menit) lalu
snapshot rasio disimpan ke logs/regime_shadow_bs_entry.jsonl.

Desain disetujui operator (opsi 2): fetch TIDAK blocking cycle entry — dijalankan
di tick berikutnya atas daftar BUY muda (≤90 menit; window m15/h1 DS masih
merepresentasikan kondisi sekitar entry). Entry_ts & entry_px diambil dari
regime_entry_bars terbaru (sumber entry resmi engine).

Kontrak keselamatan (pola K137/K139):
  * LOG-ONLY, nol efek keputusan trading.
  * Fail-open: semua error ditelan; timeout pendek (8s); 1 call/token/entry
    (dedupe permanen per entry ts).
  * Rollback: config.shadow_bs_entry_enabled=False + restart (1 flag).
  * Rate-limit aman: ~1 call per BUY (entry frekuensi rendah: ±18-60/bulan),
    jauh di bawah budget DexScreener (300 req/menit).

Catatan retro 04/11: backfill historis TIDAK mungkin (window rolling ≤24j,
median age close = 524j) — snapshot hanya valid di momen entry. 3 sampel
terdekat: rasio "bagus" ≥1,5 tetap loss (n=3, tak decidabel) → threshold
ChatGPT ≥1,5 dinyatakan UNTESTED, menunggu data forward.

K153 (07/11, kasus VOLT): tx-count buy-dominated (h1 23:3, h24 243:26) tapi
harga -4% → distribusi whale tak terbaca dari tx-count (buy kecil banyak,
sell besar sedikit). _fetch_ds_txns kini juga mengambil volume.{m5,m15,h1}
(USD-weighted) + priceChange dari RESPONS YANG SAMA (nol call tambahan).
Field vol_*/chg_* masuk row bila config.shadow_vol_snapshot_enabled=True.
Log-only, NOL efek keputusan. Rollback: flag=False → row kembali bentuk K149.

K154 (07/11, permintaan operator "GT menambal data shadow"): DS bolong
(429/down/error) pada sweep = snapshot entry hilang PERMANEN (DONE ditandai
SEBELUM fetch, dedupe tanpa retry). K154: bila DS tak menghasilkan data,
sweep fallback GeckoTerminal (_fetch_gt_txns: /networks/robinhood/tokens/
<addr>/pools — chain 4663 didukung GT, verifikasi live 07/11; liq/vol/txns
setara DS, pacing GT >=10s antar call, timeout 8s, TANPA retry → fail-open).
Row sweep kini bawa ds_src: ds|gt|no_addr|none (audit sumber data).
Rollback: config.shadow_gt_fallback_enabled=False + restart (1 flag).

K155 (07/11, "ratio vol buy/sell"): DS tak punya split buy/sell USD —
tx-count bisa buy-dominated sementara USD sell-dominated (kasus VOLT:
250:26 tapi $8K:$10K). Opsi A (disetujui operator): sweep K140 saja kini
fetch GeckoTerminal /pools/<pool>/trades (per-trade kind + volume_in_usd)
→ vr_usd_/vbuy_/vsell_ m5/m15/h1 + gt_trades_n + vr_gt_ok di row (flag
shadow_volratio_gt_enabled). 2 call GT/entry (pools→trades, gap 12s;
rate-limit /trades paling ketat — diukur live 07/11). Fail-open, log-only.
Rollback: flag=False → row kembali bentuk K154.
"""
from __future__ import annotations

import calendar
import json
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "logs" / "regime_shadow_bs_entry.jsonl"
EB_DIR = ROOT / "logs" / "regime_entry_bars"

# dedupe: entry ts (int) per token — 1 fetch per posisi, selamanya (selama proses hidup)
DONE: set = set()
DONE_MAX = 8192

_MAX_AGE_MIN = 90      # BUY lebih tua dari ini = skip (window DS tak lagi mewakili entry)
_TIMEOUT_S = 8


def _f(x):
    try:
        v = float(x)
        return v if v == v else None
    except Exception:
        return None


def _latest_unfetched_entry(max_age_min: int = _MAX_AGE_MIN) -> dict | None:
    """Entry BARU (≤max_age_min) yang belum di-fetch, dari regime_entry_bars terbaru."""
    try:
        now = time.time()
        best = None
        if not EB_DIR.exists():
            return None
        for f in EB_DIR.glob("*.json"):
            try:
                j = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            ets = _f(j.get("ts"))
            if not ets or now - ets > max_age_min * 60:
                continue
            k = (str(j.get("token", ""))[:16].lower(), int(ets))
            if k in DONE:
                continue
            if best is None or ets > best["ts"]:
                best = {
                    "ts": ets, "token16": str(j.get("token", ""))[:16].lower(),
                    "symbol": str(j.get("symbol", "")), "regime": str(j.get("regime", "")),
                    "entry_px": _f(j.get("entry_px")), "key": k,
                }
        return best
    except Exception:
        return None


def _fetch_ds_txns(full_addr: str, with_vol: bool = False) -> dict | None:
    """DexScreener pairs → pilih likuiditas terbesar → txns window + liq. Aman.

    K153: with_vol=True → sertakan volume USD + priceChange per window
    (respons sama, nol call tambahan) utk deteksi distribusi whale:
    tx-count buy-dominated tapi vol sell > vol buy + harga turun.
    """
    try:
        url = f"https://api.dexscreener.com/latest/dex/tokens/{full_addr}"
        req = urllib.request.Request(url, headers={"User-Agent": "curl/8"})
        with urllib.request.urlopen(req, timeout=_TIMEOUT_S) as resp:
            j = json.loads(resp.read().decode())
        pairs = j.get("pairs") or []
        if not pairs:
            return None
        best = max(pairs, key=lambda p: ((p.get("liquidity") or {}).get("usd") or 0))
        tx = best.get("txns") or {}
        vol = best.get("volume") or {}
        chg = best.get("priceChange") or {}
        out = {"liq_usd": (best.get("liquidity") or {}).get("usd")}
        for w in ("m5", "m15", "h1"):
            wtx = tx.get(w) or {}
            b, s = _f(wtx.get("buys")) or 0.0, _f(wtx.get("sells")) or 0.0
            out[f"bs_{w}"] = round(b / s, 2) if s else None   # None = 0 sell (tak terdefinisi)
            out[f"buys_{w}"], out[f"sells_{w}"] = b, s
            if with_vol:
                out[f"vol_{w}"] = _f(vol.get(w))              # volume USD window
                out[f"chg_{w}"] = _f(chg.get(w))              # % perubahan harga window
        return out
    except Exception:
        return None


def _full_addr_of(token16: str) -> str | None:
    """Prefix 16-char → full addr dari regime_state/*.json (sumber address engine)."""
    try:
        for f in Path(str(EB_DIR).replace("regime_entry_bars", "regime_state")).glob(f"{token16}*.json"):
            return f.stem
        return None
    except Exception:
        return None


# --- [K154 07/11] Fallback GeckoTerminal (log-only, fail-open, tanpa retry) ---
_GT_BASE = "https://api.geckoterminal.com/api/v2"
_GT_NETWORK = "robinhood"        # chain 4663 (Robinhood) — id GT diverifikasi live 07/11
_GT_TIMEOUT_S = 8
_GT_MIN_INTERVAL_S = 10.0        # GT 429 per-IP instan saat burst (Retry-After: 0 palsu)
_GT_LAST = {"ts": 0.0}


def _fetch_gt_txns(full_addr: str, with_vol: bool = False) -> dict | None:
    """[K154] Fallback GeckoTerminal — bentuk output IDENTIK _fetch_ds_txns (drop-in).

    GT: GET /networks/{net}/tokens/{addr}/pools → pool likuiditas terbesar →
    transactions.{m5,m15,h1}.buys/sells, volume_usd, price_change_percentage,
    reserve_in_usd. Pacing >=10s antar call GT (dalam window → None, fail-open;
    lane/pemanggil lain pegang jatah). Nol retry: 429 GT = bolong (row tetap
    ditulis dgn ds_ok=False oleh caller — audit chain utuh).
    """
    try:
        now = time.time()
        if now - _GT_LAST["ts"] < _GT_MIN_INTERVAL_S:
            return None  # pacing GT
        _GT_LAST["ts"] = now
        url = f"{_GT_BASE}/networks/{_GT_NETWORK}/tokens/{str(full_addr).lower()}/pools?page=1"
        req = urllib.request.Request(
            url, headers={"Accept": "application/json;version=20230302", "User-Agent": "curl/8"})
        with urllib.request.urlopen(req, timeout=_GT_TIMEOUT_S) as resp:
            j = json.loads(resp.read().decode())
        items = j.get("data") or []
        if not items:
            return None

        def _liq(p):
            try:
                return float((p.get("attributes") or {}).get("reserve_in_usd") or 0)
            except Exception:
                return 0.0

        a = (max(items, key=_liq)).get("attributes") or {}
        tx = a.get("transactions") or {}
        vol = a.get("volume_usd") or {}
        chg = a.get("price_change_percentage") or {}
        out = {"liq_usd": _f(a.get("reserve_in_usd"))}
        for w in ("m5", "m15", "h1"):
            wtx = tx.get(w) or {}
            b, s = _f(wtx.get("buys")) or 0.0, _f(wtx.get("sells")) or 0.0
            out[f"bs_{w}"] = round(b / s, 2) if s else None   # None = 0 sell
            out[f"buys_{w}"], out[f"sells_{w}"] = b, s
            if with_vol:
                out[f"vol_{w}"] = _f(vol.get(w))
                out[f"chg_{w}"] = _f(chg.get(w))
        return out
    except Exception:
        return None


# --- [K155 07/11] Vol-ratio USD buy/sell via GT /trades (opsi A: sweep saja) ---
_GT_TRADES_GAP_S = 12.0     # gap antara call pools → trades
_GT_TRADES_LIMIT = 1000


def _gt_get_json(path: str):
    """1 call GET GT dengan pacing bersama (_GT_LAST). Return (status, data|None)."""
    try:
        now = time.time()
        if now - _GT_LAST["ts"] < _GT_MIN_INTERVAL_S:
            return "pacing", None
        _GT_LAST["ts"] = now
        url = f"{_GT_BASE}{path}"
        req = urllib.request.Request(
            url, headers={"Accept": "application/json;version=20230302", "User-Agent": "curl/8"})
        with urllib.request.urlopen(req, timeout=_GT_TIMEOUT_S) as resp:
            return resp.status, json.loads(resp.read().decode())
    except Exception:
        return None, None


def _gt_parse_ts(iso_utc: str) -> float | None:
    """'2026-11-07T04:45:54Z' → epoch (UTC). None bila bentuk aneh."""
    try:
        return calendar.timegm(time.strptime(iso_utc, "%Y-%m-%dT%H:%M:%SZ"))
    except Exception:
        return None


def _gt_wait_pacing() -> None:
    """[K155] Tunggu sisa window pacing GT (maks _GT_MIN_INTERVAL_S) — dipakai
    _fetch_gt_volratio agar call pertama tak bolong hanya karena K154 fallback
    (atau lane GT lain) baru saja manggil. Blokir terbatas & hanya 1x/entry."""
    try:
        gap = _GT_MIN_INTERVAL_S - (time.time() - _GT_LAST["ts"])
        if gap > 0:
            time.sleep(min(gap, _GT_MIN_INTERVAL_S))
    except Exception:
        pass


def _fetch_gt_volratio(full_addr: str) -> dict | None:
    """[K155] Ratio vol buy/sell USD per window (m5/m15/h1) dari GT /trades.

    2 call GT: token→pools (pool likuiditas terbesar) → pool→trades (limit 1000,
    jangkauan >> h1 utk pool aktif). Agregasi offline: sum volume_in_usd per
    kind dalam window. Return dict vr_usd_/vbuy_/vsell_ {m5,m15,h1} +
    gt_trades_n, ATAU None bila bolong (429/error/pool kosong). Pacing: call
    pertama MENUNGGU sisa window (bukan bolong — lihat _gt_wait_pacing).
    Fail-open; TIDAK pernah raise. Pemanggil wajib toleran None.
    """
    try:
        _gt_wait_pacing()
        st, d = _gt_get_json(f"/networks/{_GT_NETWORK}/tokens/{str(full_addr).lower()}/pools?page=1")
        items = (d or {}).get("data") or []
        if not items:
            return None

        def _liq(p):
            try:
                return float((p.get("attributes") or {}).get("reserve_in_usd") or 0)
            except Exception:
                return 0.0

        pa = ((max(items, key=_liq)).get("attributes") or {}).get("address")
        if not pa:
            return None
        time.sleep(_GT_TRADES_GAP_S)
        st2, d2 = _gt_get_json(f"/networks/{_GT_NETWORK}/pools/{pa}/trades?limit={_GT_TRADES_LIMIT}")
        trades = (d2 or {}).get("data") or []
        if not trades:
            return None
        now = time.time()
        out: dict = {"gt_trades_n": len(trades)}
        agg = {w: [0.0, 0.0] for w in ("m5", "m15", "h1")}  # [buy_usd, sell_usd]
        for t in trades:
            a = t.get("attributes") or {}
            ts = _gt_parse_ts(a.get("block_timestamp") or "")
            if ts is None or (now - ts) > 3600:
                continue
            v = _f(a.get("volume_in_usd")) or 0.0
            w = a.get("kind")
            for win_s, key in ((300, "m5"), (900, "m15"), (3600, "h1")):
                if (now - ts) <= win_s:
                    agg[key][0 if w == "buy" else 1] += v
        for key, (b, s) in agg.items():
            out[f"vr_usd_{key}"] = (round(b / s, 3) if s > 0 else None)
            out[f"vbuy_{key}"] = round(b, 2)
            out[f"vsell_{key}"] = round(s, 2)
        return out
    except Exception:
        return None


def sweep(cfg, now: float | None = None) -> dict | None:
    """Ambil MAKSIMAL 1 entry muda per panggilan → fetch DS → append log.
    Dipanggil engine tiap cycle (cycle 60 menit; BUY muda umumnya terkejar 1x)."""
    try:
        if not getattr(cfg, "shadow_bs_entry_enabled", False):
            return None
        ent = _latest_unfetched_entry()
        if not ent:
            return None
        k = ent["key"]
        DONE.add(k)
        if len(DONE) > DONE_MAX:
            DONE.clear()
        full = _full_addr_of(ent["token16"])
        # [K153] volume USD + priceChange dari respons sama (flag terpisah)
        with_vol = bool(getattr(cfg, "shadow_vol_snapshot_enabled", False))
        ds = _fetch_ds_txns(full, with_vol=with_vol) if full else None
        # [K154] DS bolong → fallback GeckoTerminal (flag shadow_gt_fallback_enabled)
        if ds is None and full and getattr(cfg, "shadow_gt_fallback_enabled", False):
            ds = _fetch_gt_txns(full, with_vol=with_vol)
            ds_src = "gt" if ds is not None else "none"
        elif ds is not None:
            ds_src = "ds"
        elif not full:
            ds_src = "no_addr"
        else:
            ds_src = "none"
        # [K155] vol-ratio USD buy/sell via GT /trades (opsi A — sweep saja)
        vr_gt = None
        if full and getattr(cfg, "shadow_volratio_gt_enabled", False):
            vr_gt = _fetch_gt_volratio(full)
        row = {
            "ts": round(float(now if now is not None else time.time()), 1),
            "entry_ts": ent["ts"],
            "iso": time.strftime("%d/%m %H:%M:%S", time.localtime(float(now if now is not None else time.time()))),
            "token16": ent["token16"],
            "symbol": ent["symbol"],
            "regime": ent["regime"],
            "entry_px": ent["entry_px"],
            "fetch_delay_min": round(((now if now is not None else time.time()) - ent["ts"]) / 60, 1),
            "bs_m5": (ds or {}).get("bs_m5"),
            "bs_m15": (ds or {}).get("bs_m15"),
            "bs_h1": (ds or {}).get("bs_h1"),
            "buys_h1": (ds or {}).get("buys_h1"),
            "sells_h1": (ds or {}).get("sells_h1"),
            "liq_usd": (ds or {}).get("liq_usd"),
            # [K153] volume USD + priceChange (bila flag on, else tidak ada key)
            **{k: (ds or {}).get(k) for k in
               ("vol_m5", "vol_m15", "vol_h1", "chg_m5", "chg_m15", "chg_h1")
               if with_vol},
            # [K155] vol-ratio USD buy/sell via GT /trades (bila flag on, else tak ada key)
            **{k: (vr_gt or {}).get(k) for k in
               ("vr_usd_m5", "vr_usd_m15", "vr_usd_h1",
                "vbuy_m5", "vbuy_m15", "vbuy_h1",
                "vsell_m5", "vsell_m15", "vsell_h1", "gt_trades_n")
               if vr_gt is not None},
            **({"vr_gt_ok": vr_gt is not None}
               if getattr(cfg, "shadow_volratio_gt_enabled", False) else {}),
            "ds_ok": ds is not None,
            "ds_src": ds_src,  # [K154] ds|gt|no_addr|none — audit sumber data
        }
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=True) + "\n")
        return row
    except Exception:
        return None


def reset() -> None:
    """Test helper."""
    DONE.clear()
