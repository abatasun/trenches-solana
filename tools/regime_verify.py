# -*- coding: utf-8 -*-
"""[L1 07/10] Verifikator silang bar/exit regime — READ-ONLY.

Untuk setiap baris EXIT di logs/regime_exit_diag.csv:
  token16 -> alamat penuh (glob logs/regime_state) -> pool (DexScreener)
  -> OHLCV 5m independen (GeckoTerminal) pada bucket [bar_ts, bar_ts+4h)
  -> bandingkan bar bot (h/l/c) vs candle luar.

Verdict:
  MATCH            bar bot ≈ sumber luar (h/l/c dalam ±2%)
  WICK_UNVERIFIED  high bot > sumber luar (wk phantom -> trail/SL palsu) [BERBAHAYA]
  BAR_HIGH_MISSED  high bot < sumber luar (bar bot tidak melihat puncak nyata)
  LOW_UNVERIFIED   low bot < sumber luar (SL bisa terpicu wick palsu)
  PRICE_MISMATCH   close bot jauh dari close luar (>2%)
  NO_POOL / NO_CANDLES / ERROR  tidak dapat diverifikasi

Output : logs/regime_verify.csv (append; dedup per token16+bar_ts)
Sifat  : tidak menyentuh state/journal/diag bot. Tidak mencetak kredensial.
Pakai  : python tools/regime_verify.py [--last N] [--all]
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "logs"
DIAG = LOGS / "regime_exit_diag.csv"
STATE = LOGS / "regime_state"
OUT = LOGS / "regime_verify.csv"
WIB = timezone(timedelta(hours=7))

COLS = ["ts_run_wib", "token16", "sym", "bar_ts_wib", "bot_h", "bot_l", "bot_c",
        "gt_h", "gt_l", "gt_c", "n_candles", "r_high", "r_low", "r_close",
        "verdict", "chain", "pool", "n_pools", "px_min", "px_max", "spread_pct",
        "quote", "bot_pool", "pool_hit", "pool_hit_gt", "bar_src", "pool_age_h", "note"]

UA = {"User-Agent": "regime-verify/1.0 (read-only audit)"}
TOL = 0.02  # 2%


def http_json(url: str, tries: int = 3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:
            last = e
            time.sleep(1.5 * (i + 1))
    raise last


def full_addr(token16: str):
    g = glob.glob(os.path.join(str(STATE), token16 + "*.json"))
    if not g:
        return None
    return os.path.basename(g[0]).replace(".json", "")


POOLS = []   # [L1+] diisi dex_pool: (chain, pair, px_usd, liq, quote)


def dex_pool(tok: str):
    """-> (chain_id, pair_address, price_usd, likuiditas) pool terbesar.

    Semua pool token ini (quote berbeda: NVDA/USDG/WETH) disimpan di POOLS
    supaya harga bot bisa diuji ke SELURUH pasar, bukan hanya 1 pool.
    """
    global POOLS
    d = http_json(f"https://api.dexscreener.com/latest/dex/tokens/{tok}")
    best = None
    POOLS = []
    for p in (d.get("pairs") or []):
        bt = ((p.get("baseToken") or {}).get("address") or "").lower()
        if bt != tok.lower():
            continue
        liq = float(((p.get("liquidity") or {}).get("usd") or 0))
        try:
            _px = float(p.get("priceUsd") or 0)
        except Exception:
            _px = 0.0
        POOLS.append((p.get("chainId"), p.get("pairAddress"), _px, liq,
                      ((p.get("quoteToken") or {}).get("symbol") or "?")))
        if best is None or liq > best[3]:
            best = (p.get("chainId"), p.get("pairAddress"), _px, liq)
    return best


def gt_ohlcv(chain: str, pool: str, bar_ts: float, until: float = None):
    """Candle 5m bucket [bar_ts, bar_ts+4h), dibatasi sampai jam `until`."""
    now = time.time()
    url = (f"https://api.geckoterminal.com/api/v2/networks/{chain}/pools/{pool}"
           f"/ohlcv/minute?aggregate=5&limit=1000&currency=usd")
    hi = (until + 300) if until else (bar_ts + 4 * 3600)
    if hi < now - 3 * 86400:
        url += f"&before_timestamp={int(hi)}"
    d = http_json(url)
    try:
        lst = d["data"]["attributes"]["ohlcv_list"]
    except Exception:
        return []
    out = []
    for c in lst:  # [ts, o, h, l, c, v]
        t = float(c[0])
        if bar_ts <= t < bar_ts + 4 * 3600 and (until is None or t <= until + 300):
            out.append(c)
    return sorted(out, key=lambda r: r[0])


def gt_pool_info(chain: str, pool: str):
    """[b 07/10] Identitas pool di GeckoTerminal — independen dari DexScreener.

    Dipakai saat DS tak memuat pool bot (pool_hit=0): buktikan pool-nya tetap ADA.
    -> (dex, reserve_usd, created) | None
    """
    d = http_json(f"https://api.geckoterminal.com/api/v2/networks/{chain}/pools/{pool}")
    a = ((d.get("data") or {}).get("attributes") or {})
    if not a:
        return None
    return (str(a.get("dex_id") or "?"), float(a.get("reserve_in_usd") or 0),
            str(a.get("pool_created_at") or "")[:19])


def verify_row(row: dict, now_price_ok=True):
    tok16 = (row.get("token16") or "").strip()
    rec = {c: "" for c in COLS}
    rec["ts_run_wib"] = datetime.now(WIB).strftime("%Y-%m-%d %H:%M:%S")
    rec["token16"] = tok16
    rec["sym"] = row.get("sym", "")
    try:
        bar_ts = float(row.get("bar_ts") or 0)
    except Exception:
        bar_ts = 0
    try:
        ts_ev = float(datetime.strptime((row.get("ts_wib") or "")[:19],
                                        "%Y-%m-%d %H:%M:%S").replace(tzinfo=WIB).timestamp())
    except Exception:
        ts_ev = 0.0
    if not bar_ts:
        bar_ts = ts_ev                     # baris K85: tak ada bar, pakai jam exit
    rec["bar_ts_wib"] = (datetime.fromtimestamp(bar_ts, WIB).strftime("%Y-%m-%d %H:%M")
                         if bar_ts else "")
    bh = float(row.get("bar_h") or 0)
    bl = float(row.get("bar_l") or 0)
    bc = float(row.get("bar_c") or 0)
    ev_px = float(row.get("ev_price") or row.get("live_px") or 0)
    rec["bot_h"], rec["bot_l"], rec["bot_c"] = bh, bl, bc
    if not (tok16 and bar_ts):
        rec["verdict"] = "ERROR"
        rec["note"] = "token16/ts kosong"
        return rec

    full = full_addr(tok16)
    if not full:
        rec["verdict"] = "ERROR"
        rec["note"] = "alamat penuh tak ditemukan di state/"
        return rec
    # [B 07/10] baris lama (pra-B) tak punya kolom pool → ambil dari state.
    _st_pool, _st_src = "", ""
    try:
        _sp = os.path.join(str(STATE), full + ".json")
        if os.path.exists(_sp):
            _sd = json.loads(open(_sp, encoding="utf-8").read())
            _st_pool = (_sd.get("pool_address") or "")
            _st_src = (_sd.get("bar_src") or "")
    except Exception:
        pass
    try:
        pool = dex_pool(full)
    except Exception as e:
        rec["verdict"] = "ERROR"
        rec["note"] = "dexscreener: " + str(e)[:70]
        return rec
    if not pool:
        rec["verdict"] = "NO_POOL"
        rec["note"] = "tidak ada pair dgn base=%s" % full[:12]
        return rec
    chain, pooladdr, px_usd, liq = pool
    rec["chain"], rec["pool"] = chain, pooladdr
    # [B 07/10] pakai pool yang DICATAT bot; verifikator tak lagi menebak "terbesar".
    _bp = (row.get("pool") or _st_pool or "").strip().lower()
    rec["bot_pool"] = _bp
    rec["bar_src"] = row.get("bar_src", "") or _st_src
    rec["pool_age_h"] = row.get("pool_age_h", "")
    _gpnote = ""
    if _bp:
        _hit = [q for q in POOLS if (q[1] or "").lower() == _bp]
        if _hit:
            chain, pooladdr, px_usd, liq = _hit[0][0], _hit[0][1], _hit[0][2], _hit[0][3]
            rec["chain"], rec["pool"], rec["pool_hit"] = chain, pooladdr, 1
        else:
            rec["pool_hit"] = 0
            # [b 07/10] DS tak memuat pool bot → tanya Gecko (sumber independen)
            try:
                _gp = gt_pool_info(chain, _bp)
                rec["pool_hit_gt"] = 1 if _gp else 0
            except Exception as _ge:
                # [b 07/10] FAIL-OPEN TIDAK BOLEH SENYAP: -1 = tak bisa dipastikan (GT error),
                # 0 = Gecko menjawab dan pool-nya memang tak ada. Dua hal yang berbeda!
                _gp = None
                rec["pool_hit_gt"] = -1
                _gpnote = " | gt-pool: " + str(_ge)[:38]
            if _gp:
                _gpnote = " | pool bot ADA di Gecko (dex=%s liq=$%.0f %s)" % (_gp[0], _gp[1], _gp[2])
    rec["note"] = "liq=$%.0f ds_px=$%.8f" % (liq, px_usd)
    if _bp and rec.get("pool_hit") == 0:
        rec["note"] += " | pool bot TAK ADA di DS" + _gpnote
    if (rec.get("bar_src") or "") == "gmgn":
        rec["note"] += " | bar GMGN (per-token, bukan per-pool)"
    _pxs = [q[2] for q in POOLS if q[2] > 0]
    _sp = ((max(_pxs) / min(_pxs) - 1) * 100) if len(_pxs) > 1 else 0.0
    rec["n_pools"] = len(POOLS)
    rec["px_min"], rec["px_max"] = (min(_pxs) if _pxs else 0), (max(_pxs) if _pxs else 0)
    rec["spread_pct"] = round(_sp, 1)
    rec["quote"] = "+".join(sorted({str(q[4]) for q in POOLS}))
    if _sp > 10:
        rec["note"] += " | POOL_SPREAD %.0f%%" % _sp
    if not bh:
        # Baris tanpa bar (K85 live / intra-bar): hanya harga fill yg bisa diuji,
        # dibanding candle 5m terakhir SEBELUM jam exit (bukan sesudahnya).
        try:
            cds = gt_ohlcv(chain, pooladdr, bar_ts - 4 * 3600)
        except Exception as e:
            rec["note"] += " | gt: " + str(e)[:50]
            return ds_only(rec, ev_px)
        if not cds:
            rec["note"] += " | tak ada candle sebelum jam exit"
            return ds_only(rec, ev_px)
        gc = float(cds[-1][4])
        rec["gt_c"] = gc
        rp = (ev_px / gc) if gc else 0
        rec["r_close"] = round(rp, 4)
        rec["verdict"] = ("PRICE_ONLY_MATCH" if abs(rp - 1) <= 0.05
                          else "PRICE_ONLY_MISMATCH")
        rec["note"] += " | bar kosong: fill=$%.8g candle5m=$%.8g" % (ev_px, gc)
        return rec
    try:
        cds = gt_ohlcv(chain, pooladdr, bar_ts, until=(ts_ev or None))
    except Exception as e:
        rec["note"] += " | gt: " + str(e)[:50]
        return ds_only(rec, bc)
    if not cds:
        rec["note"] += " | tak ada candle di bucket"
        return ds_only(rec, bc)
    gh = max(float(c[2]) for c in cds)
    gl = min(float(c[3]) for c in cds)
    gc = float(cds[-1][4])
    rec["gt_h"], rec["gt_l"], rec["gt_c"] = gh, gl, gc
    rec["n_candles"] = len(cds)
    rh, rl, rc = (bh / gh if gh else 0), (bl / gl if gl else 0), (bc / gc if gc else 0)
    rec["r_high"], rec["r_low"], rec["r_close"] = round(rh, 4), round(rl, 4), round(rc, 4)
    if abs(rc - 1.0) > TOL:
        # [B 07/10] pool bot TERIDENTIFIKASI (pool_hit=1) → jangan vonis "off market" lagi.
        _fp = bc or ev_px
        _inbucket = bool(gl and gh and _fp and gl * (1 - TOL) <= _fp <= gh * (1 + TOL))
        if rec.get("pool_hit") == 1 and _inbucket:
            _edge = (abs(_fp / gl - 1) <= TOL) or (abs(_fp / gh - 1) <= TOL)
            rec["verdict"] = "FILL_AT_BUCKET_EDGE" if _edge else "FILL_IN_BUCKET"
            rec["note"] += (" | pool bot BENAR; fill $%.8g ADA di bucket pool bot"
                            " [$%.8g..$%.8g] (%d candle)" % (_fp, gl, gh, len(cds)))
            return rec
        if rec.get("pool_hit") == 1:
            rec["verdict"] = "BASIS_VS_OWN_POOL"    # pool bot dikenal tapi basis tak cocok → K20/K96
            rec["note"] += " | basis tak cocok POOL MILIK BOT sendiri"
            return rec
        _pxs = [q[2] for q in POOLS if q[2] > 0]
        if _pxs and not any(abs(bc / q - 1) <= TOL for q in _pxs):
            rec["verdict"] = "BOT_OFF_MARKET"      # tak ada pool yg setuju → basis salah
            rec["note"] += " | bot di luar range SEMUA pool"
        elif _bp and any(abs(bc / q[2] - 1) <= TOL for q in POOLS
                         if q[2] > 0 and (q[1] or "").lower() != _bp):
            rec["verdict"] = "POOL_DRIFT"          # basis cocok pool LAIN, bukan yg dicatat
            rec["note"] += " | basis bot = pool lain (drift)"
        else:
            rec["verdict"] = "PRICE_MISMATCH"
    elif rh > 1 + TOL:
        rec["verdict"] = "WICK_UNVERIFIED"
    elif rl < 1 - TOL:
        rec["verdict"] = "LOW_UNVERIFIED"
    elif rh < 1 - TOL:
        rec["verdict"] = "BAR_HIGH_MISSED"
    else:
        rec["verdict"] = "MATCH"
    # [b 07/10] identitas pool lewat Gecko walau DS tak memuatnya — harga cocok + pool ADA
    if rec.get("verdict") == "MATCH" and rec.get("pool_hit") == 0 and rec.get("pool_hit_gt") == 1:
        rec["verdict"] = "MATCH_GT_POOL"
    return rec


def load_done():
    done = set()
    if OUT.exists():
        with open(OUT, "r", encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                done.add((r.get("token16", ""), str(r.get("bar_ts_wib", ""))))
    return done


def _dedupe_key(rec):
    return (str(rec.get("token16", "")).strip(), str(rec.get("bar_ts_wib", "")).strip())


def _drop_dupes(rec):
    """[B 07/10] satu verdict per (token, bar) — --redo/ulang tak boleh menumpuk baris basi."""
    if not OUT.exists():
        return
    with open(OUT, "r", encoding="utf-8-sig", newline="") as f:
        rd = list(csv.DictReader(f))
    k = _dedupe_key(rec)
    keep, drop = [], 0
    for r in rd:
        if _dedupe_key(r) == k:
            drop += 1
        else:
            keep.append(r)
    if not drop:
        return
    with open(OUT, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for r in keep:
            w.writerow({c: r.get(c, "") for c in COLS})
    print("[verify] dedupe: %d baris lama utk %s %s dibuang" % (drop, k[0], k[1]))


def append(rec):
    new = not OUT.exists()
    if not new:  # [FIX 07/10] header lama != COLS -> arsip + mulai baru (data turunan, bisa di-regenerate --redo)
        with open(OUT, "r", encoding="utf-8-sig", newline="") as f0:
            hdr = [c.strip() for c in (f0.readline() or "").lstrip("\ufeff").rstrip("\r\n").split(",") if c.strip()]
        if hdr != COLS:
            bak = OUT.with_name("regime_verify_legacy_%d.csv" % int(time.time()))
            os.replace(OUT, bak)
            print("[verify] header lama %d kol != %d -> arsip %s" % (len(hdr), len(COLS), bak.name))
            new = True
        else:
            _drop_dupes(rec)
    with open(OUT, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        if new:
            w.writeheader()
        w.writerow({c: rec.get(c, "") for c in COLS})


def ds_only(rec, px):
    """[FIX 07/10] GT gagal/429: jangan kehilangan temuan — simpulkan dari harga pool DS saja."""
    _pxs = [q[2] for q in POOLS if q[2] > 0]
    if rec.get("pool_hit") == 1 and px:
        # [B 07/10] pool bot SUDAH dikenal → harga-kini ≠ harga-bucket BUKAN bukti basis salah.
        rec["verdict"] = "NEEDS_GT_OWN_POOL"
        rec["note"] += " | pool bot dikenal; GT 429 → timing tak bisa dinilai (bukan off-market)"
        return rec
    if rec.get("pool_hit_gt") == 1 and px:
        # [b 07/10] identitas pool sudah terbukti di Gecko; harga-kini tak bisa diuji
        rec["verdict"] = "NEEDS_GT_POOL"
        rec["note"] += " | pool bot ADA di Gecko; butuh candle utk uji timing"
        return rec
    if px and _pxs:
        if not any(abs(px / q - 1) <= TOL for q in _pxs):
            rec["verdict"] = "BOT_OFF_MARKET"
            rec["note"] += " | dasar DS saja: bot di luar SEMUA pool (%d pool)" % len(_pxs)
            return rec
        rec["verdict"] = "PRICE_DS_OK_GT_MISSING"
        rec["note"] += " | DS setuju; candle GT tak tersedia"
        return rec
    rec["verdict"] = "ERROR"
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--last", type=int, default=10)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--redo", action="store_true", help="abaikan dedup")
    a = ap.parse_args()
    if not DIAG.exists():
        print("diag csv belum ada:", DIAG)
        return 1
    with open(DIAG, "r", encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f)
                if (r.get("kind") or "").upper() == "EXIT"
                and (r.get("bar_ts") or r.get("ev_price") or r.get("live_px"))]
    rows = rows if a.all else rows[-a.last:]
    done = set() if a.redo else load_done()
    n = 0
    for r in rows:
        if r.get("bar_ts"):
            key = (r.get("token16", ""), datetime.fromtimestamp(float(r["bar_ts"]), WIB)
                   .strftime("%Y-%m-%d %H:%M"))
        else:                                   # K85: kunci pakai jam exit
            key = (r.get("token16", ""), (r.get("ts_wib") or "")[:16])
        if key in done:
            print("skip (sudah diverifikasi):", key)
            continue
        rec = verify_row(r)
        append(rec)
        n += 1
        print("%-18s %-19s %-16s r_h=%-7s r_c=%-7s %s" % (
            rec["token16"], rec["bar_ts_wib"], rec["verdict"],
            rec["r_high"], rec["r_close"], rec["note"][:46]))
        time.sleep(1.2)  # sopan ke API gratis
    print("selesai: %d baris diverifikasi -> %s" % (n, OUT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
