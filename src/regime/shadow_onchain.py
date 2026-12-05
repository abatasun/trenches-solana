# -*- coding: utf-8 -*-
"""C3 — sampler SHADOW harga pool on-chain (BACA-SAJA, aditif, fail-open).

Kenapa "shadow": engine live TIDAK boleh berubah perilakunya sebelum data
on-chain terkumpul & lolos uji OOS split-waktu (aturan user: gate/aturan baru
wajib OOS dulu). Modul ini hanya MENGUMPULKAN BUKTI:

  1. `logs/regime_onchain_shadow.jsonl` — satu baris JSON per sampel (audit
     lengkap: px_api vs px_onchain, dev dua lapis, verdict, block pin);
  2. kolom aditif di jurnal utama (`px_onchain`, `dev_onchain_pct`,
     `dev_usd_pct`, `onchain_kind`, `onchain_block`, `onchain_hash`,
     `onchain_verdict`) yang ditempel ke baris BUY/SELL bila sampel masih segar
     (`ttl_s`). Baris lama tetap valid (kolom kosong) — pola migrasi jurnal
     yang sudah dipakai 3x di engine.

NOL GATE: ENTRY/EXIT/SL/TP/trailing TIDAK membaca modul ini. Fail-open: error
apa pun dicatat sebagai verdict `NO-DATA`/`FAIL`, tidak pernah dilempar ke loop
trading (pemanggil tetap membungkus try/except).

Bukti rancangan C2 yang membentuk modul ini (live 10/10):
  * revert EVM = jawaban sah node (bukan hop mati) → verdict per-SAMPEL;
  * `priceUsd` DexScreener TERTINGGAL saat pool bergerak cepat → dev HARD
    dihitung pada satuan quote (ETH-terms); `priceUsd` hanya ADVISORY.

Dua jalur pakai:
  * `sample_now(...)` — pin + baca SATU sampel saat itu juga (dipakai engine:
    baris jurnal jadi fresh, lag ~0 detik bukan ~1 siklus);
  * `add()/flush()`  — kumpulkan banyak lalu baca sekaligus dgn SATU block-pin
    (utk CLI/kajian; satu siklus = satu blockTag).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
SHADOW_PATH = ROOT / "logs" / "regime_onchain_shadow.jsonl"

# Urutan kolom WAJIB sama dengan urutan di engine._journal_write (+ header).
COLS = ("px_onchain", "dev_onchain_pct", "dev_usd_pct", "onchain_kind",
        "onchain_block", "onchain_hash", "onchain_verdict", "onchain_pool")
EMPTY_COLS = ("",) * len(COLS)

DEFAULT_BUDGET_S = 30.0     # jatah waktu baca RPC per siklus (cycle tak boleh tersandera)
DEFAULT_DEPTH_BUDGET_S = 20.0  # jatah khusus depth/siklus (terpisah dari jatah harga)
DEFAULT_TTL_S = 900.0       # sampel dianggap segar 15 menit utk ditempel ke baris jurnal
HASH_KEEP = 18              # hash block disimpan pendek (cukup deteksi reorg)
MAX_DEV_HARD = "1.0"
MAX_DEV_USD = "2.0"
NO_DATA = "NO-DATA"


def _num(x, fmt="{:.10g}"):
    """Angka -> string ringkas utk CSV. None/'' -> ''."""
    if x is None or x == "":
        return ""
    try:
        return fmt.format(float(x))
    except Exception:                                        # noqa: BLE001
        return ""


def _sgn(x, fmt="{:+.4f}"):
    if x is None or x == "":
        return ""
    try:
        return fmt.format(float(x))
    except Exception:                                        # noqa: BLE001
        return ""


def _json_default(x):
    """Decimal/int besar -> float (JSONL audit; presisi penuh tinggal di jurnal CSV)."""
    try:
        return float(x)
    except Exception:                                        # noqa: BLE001
        return str(x)


class OnchainShadow:
    """Kumpulkan sampel harga on-chain utk posisi terbuka; nol efek ke keputusan.

    Ketergantungan disuntik (`reader`/`pin_fn`/`clock`) supaya bisa diuji tanpa
    jaringan sama sekali.
    """

    def __init__(self, reader=None, pin_fn=None, path=None, enabled=True,
                 budget_s=DEFAULT_BUDGET_S, ttl_s=DEFAULT_TTL_S,
                 depth_budget_s=DEFAULT_DEPTH_BUDGET_S,
                 clock=time.time, max_items=40,
                 max_dev_hard=MAX_DEV_HARD, max_dev_usd=MAX_DEV_USD,
                 depth_reader=None):
        self.reader = reader
        self.depth_reader = depth_reader      # [C4] opsional: kedalaman/impact dari log Swap
        self.pin_fn = pin_fn
        self.path = Path(path) if path is not None else SHADOW_PATH
        self.enabled = bool(enabled)
        self.budget_s = float(budget_s)
        self.depth_budget_s = None if depth_budget_s is None else float(depth_budget_s)
        self._depth_spent = {}
        self.ttl_s = float(ttl_s)
        self.clock = clock
        self.max_items = int(max_items)
        self.max_dev_hard = max_dev_hard
        self.max_dev_usd = max_dev_usd
        self._pending: dict = {}      # token16 -> item (dedup per siklus)
        self._latest: dict = {}       # token16 -> record terakhir (utk kolom jurnal)
        self._spent: dict = {}        # cycle -> detik RPC terpakai (jatah budget_s)
        self.stats: dict = {"flush": 0, "n": 0, "ok": 0, "warn": 0, "fail": 0,
                            "no_data": 0, "skip": 0, "budget_skip": 0}
        self.last_error = None

    # ---------- pembentuk item ----------
    def _item(self, token, symbol=None, pool=None, px_api=None, px_src=None,
              ev_kind=None, cycle=None):
        return {"token": str(token).lower(), "symbol": symbol or "",
                "pool": str(pool or "").lower(), "px_api": px_api,
                "px_src": px_src or "", "ev_kind": ev_kind or "", "cycle": cycle}

    # ---------- jalur 1: sampel langsung (engine) ----------
    def sample_now(self, token, symbol=None, pool=None, px_api=None, px_src=None,
                   ev_kind=None, cycle=None):
        """Pin + baca SATU sampel sekarang; tulis JSONL; kembalikan record.

        Tidak pernah melempar. `None` bila fitur mati / jatah waktu siklus habis.
        """
        if not self.enabled or not token:
            return None
        ck = cycle
        if self._spent.get(ck, 0.0) > self.budget_s:
            self.stats["budget_skip"] = self.stats.get("budget_skip", 0) + 1
            return None
        item = self._item(token, symbol, pool, px_api, px_src, ev_kind, cycle)
        t0 = self.clock()
        try:
            view = self.pin_fn() if self.pin_fn else None
        except Exception as e:                               # noqa: BLE001
            rec = self._record(item, cycle,
                               err=f"pin: {type(e).__name__}: {str(e)[:70]}")
        else:
            rec = self._sample_one(item, view, cycle)
        try:
            self._spent[ck] = self._spent.get(ck, 0.0) + (self.clock() - t0)
        except Exception:                                    # noqa: BLE001
            pass
        self._write_rows([rec])
        self._bump([rec], 0)
        return rec

    # ---------- jalur 2: batch + satu block-pin per siklus ----------
    def add(self, token, symbol=None, pool=None, px_api=None, px_src=None,
            ev_kind=None, cycle=None):
        """Daftarkan sampel tertunda (dedup: yang terakhir menang)."""
        if not self.enabled or not token:
            return False
        it = self._item(token, symbol, pool, px_api, px_src, ev_kind, cycle)
        self._pending[it["token"][:16]] = it
        return True

    def pending_count(self):
        return len(self._pending)

    def flush(self, cycle=None):
        """Baca semua sampel tertunda dgn SATU block-pin. Tidak melempar."""
        if not self.enabled:
            return {"enabled": False}
        items = list(self._pending.values())
        self._pending = {}
        if not items:
            return {"enabled": True, "n": 0, "ok": 0, "warn": 0, "fail": 0,
                    "no_data": 0, "skip": 0, "block": None}
        if len(items) > self.max_items:
            items = items[:self.max_items]
        t0 = self.clock()
        view, pin_err = None, None
        try:
            view = self.pin_fn() if self.pin_fn else None
        except Exception as e:                               # noqa: BLE001
            pin_err = f"pin: {type(e).__name__}: {str(e)[:70]}"
        recs, skip = [], 0
        # [K101 21/10] prioritas token ber-posisi: exit monitoring butuh kolom
        # on-chain paling awal; token event-only boleh ter-skip bila budget tipis.
        items.sort(key=lambda x: 0 if x.get("ev_kind") in ("BUY", "SELL") else 1)
        for it in items:
            if pin_err is not None:
                recs.append(self._record(it, cycle, err=pin_err))
                continue
            if self.clock() - t0 > self.budget_s:
                skip += 1
                continue
            recs.append(self._sample_one(it, view, cycle))
        self._write_rows(recs)
        out = self._bump(recs, skip)
        out["block"] = (getattr(view, "block_number", None) if view is not None else None)
        out["elapsed_s"] = round(self.clock() - t0, 2)
        if pin_err is not None:
            out["err"] = pin_err
        return out

    # ---------- sampling 1 item ----------
    def _sample_one(self, it, view, cycle):
        try:
            r = self.reader(it, view) if self.reader else {}
        except Exception as e:                               # noqa: BLE001
            return self._record(it, cycle,
                                err=f"{type(e).__name__}: {str(e)[:90]}", view=view)
        return self._record(it, cycle, r=r, view=view)

    def _record(self, it, cycle, r=None, err=None, view=None):
        rec = {"ts": self.clock(), "cycle": cycle, "token": it["token"],
               "token16": it["token"][:16], "symbol": it.get("symbol") or "",
               "pool": it.get("pool") or "", "ev_kind": it.get("ev_kind") or "",
               "px_api": it.get("px_api"), "px_src": it.get("px_src") or ""}
        if err is not None or r is None:
            rec.update({"verdict": NO_DATA, "err": err or "tanpa data",
                        "px_onchain": None})
            self._latest.pop(rec["token16"], None)
            return rec
        from . import money, onchain_price as op       # impor lokal: hindari siklus impor
        px, ds_usd = r.get("px_usd"), r.get("ds_px_usd")
        dev_usd = (money.dev_pct(px, ds_usd)
                   if (px is not None and ds_usd is not None) else None)
        if (r.get("quote_kind") == "eth" and r.get("ds_px_native") is not None
                and r.get("px_base_in_quote") is not None):
            hard, lab = money.dev_pct(r["px_base_in_quote"], r["ds_px_native"]), "ETH-terms"
        else:
            hard, lab = dev_usd, "USD-terms"
        v = op.price_verdict(px_usd=px, dev_hard_pct=hard, dev_usd_pct=dev_usd,
                             tick_ok=bool(r.get("tick_ok", False)),
                             agree=bool(r.get("agree", True)), label_hard=lab,
                             max_dev_hard=self.max_dev_hard,
                             max_dev_usd=self.max_dev_usd)
        # OK = harga sehat · WARN = dipakai tapi ada peringatan (mis. DS tertinggal)
        # · FAIL = konsistensi internal gagal → kolom ditulis TAPI ditandai FAIL
        # (konsumen wajib fail-closed: verdict FAIL == tanpa data).
        code = "OK" if v["ok"] else "FAIL"
        if v["ok"] and v.get("warn"):
            code = "WARN"
        rec.update({"verdict": code, "reasons": v.get("reasons"), "warn": v.get("warn"),
                    "px_onchain": px, "px_base_in_quote": r.get("px_base_in_quote"),
                    "dev_onchain_pct": hard, "dev_usd_pct": dev_usd,
                    "dev_onchain_label": lab,
                    "dev_api_pct": money.dev_pct(px, it.get("px_api")),
                    "kind": r.get("kind"), "quote_kind": r.get("quote_kind"),
                    "dec_base": r.get("dec_base"), "dec_quote": r.get("dec_quote"),
                    "tick": r.get("tick"), "tick_ok": bool(r.get("tick_ok", False)),
                    "tick_dev_pct": r.get("tick_dev_pct"),
                    "block": r.get("block") if r.get("block") is not None
                    else getattr(view, "block_number", None),
                    "block_hash": r.get("block_hash") or getattr(view, "block_hash", None),
                    "anchor_eth_usd": r.get("anchor"), "err": None})
        # [K103 22/10] bukti cross-rate ikut record (observability, tanpa efek gate)
        if r.get("crossrate_usdg_per_quote") is not None:
            rec["crossrate_usdg_per_quote"] = r["crossrate_usdg_per_quote"]
            rec["crossrate_pool"] = r.get("crossrate_pool")
        # [C4] kedalaman/impact entry-EXIT dari replay log `Swap` (aditif ke JSONL saja,
        # TIDAK menyentuh skema jurnal & TIDAK menyentuh gate). Gagal = catat, lanjut.
        if self.depth_reader is not None:
            # [C4] depth = 1 eth_getLogs tambahan. Jatah KHUSUS per siklus supaya
            # jatah pembacaan harga (C3) tidak termakan; biaya depth TIDAK
            # dimasukkan ke _spent (lane harga tak boleh terpengaruh).
            if self.depth_budget_s is not None and self._depth_spent.get(cycle, 0.0) >= self.depth_budget_s:
                rec["depth_err"] = "jatah depth siklus habis"
            else:
                _t0 = self.clock()
                try:
                    extra = self.depth_reader(it, view, r) or {}
                except Exception as e:                       # noqa: BLE001
                    extra = {"depth_err": f"{type(e).__name__}: {str(e)[:70]}"}
                # [K101 21/10] depth_status EMPTY = pool sepi (data valid, bukan
                # kegagalan) — masuk record TANPA menyalakan depth_err. RPC-gagal
                # tetap depth_err. Konsumen lama (grep "tak ada titik") tak rusak:
                # string itu memang dihapus dari produsen.
                if isinstance(extra, dict) and extra.get("depth_status") == "EMPTY":
                    extra.pop("depth_err", None)
                try:
                    self._depth_spent[cycle] = self._depth_spent.get(cycle, 0.0) + (self.clock() - _t0)
                except Exception:                            # noqa: BLE001
                    pass
                if isinstance(extra, dict):
                    rec.update(extra)
        self._latest[rec["token16"]] = rec
        return rec

    # ---------- I/O + statistik ----------
    def _write_rows(self, recs):
        if not recs:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                for r in recs:
                    f.write(json.dumps(r, ensure_ascii=False, default=_json_default) + "\n")
        except Exception as e:                               # noqa: BLE001
            self.last_error = f"tulis-jsonl: {type(e).__name__}: {str(e)[:60]}"

    def _bump(self, recs, skip):
        out = {"enabled": True, "n": len(recs), "skip": skip,
               "ok": sum(1 for r in recs if r.get("verdict") == "OK"),
               "warn": sum(1 for r in recs if r.get("verdict") == "WARN"),
               "fail": sum(1 for r in recs if r.get("verdict") == "FAIL"),
               "no_data": sum(1 for r in recs if r.get("verdict") == NO_DATA)}
        self.stats["flush"] = self.stats.get("flush", 0) + 1
        for k in ("n", "ok", "warn", "fail", "no_data", "skip"):
            self.stats[k] = self.stats.get(k, 0) + out[k]
        return out

    # ---------- konsumsi ----------
    def latest(self, token16):
        """Record sampel terakhir utk token16 (tanpa cek TTL) atau None."""
        return self._latest.get(str(token16 or "")[:16])

    def has_fresh(self, token16, max_age_s: float = 600.0):
        """True bila token16 punya sampel lebih muda dari max_age_s (dedup hook)."""
        rec = self.latest(token16)
        if rec is None:
            return False
        try:
            return (self.clock() - float(rec.get("ts") or 0)) <= float(max_age_s)
        except Exception:                                    # noqa: BLE001
            return False

    def cols(self, token16, now=None):
        """7 nilai kolom jurnal; kosong bila tak ada sampel / sudah kedaluwarsa."""
        rec = self.latest(token16)
        if rec is None:
            return list(EMPTY_COLS)
        now = self.clock() if now is None else now
        try:
            stale = (now - float(rec.get("ts") or 0)) > self.ttl_s
        except Exception:                                    # noqa: BLE001
            stale = True
        if stale:
            return list(EMPTY_COLS)
        if rec.get("verdict") == NO_DATA:
            return list(EMPTY_COLS)          # fail-closed: tak ada angka → kolom kosong
        bh = rec.get("block_hash")
        return [_num(rec.get("px_onchain")), _sgn(rec.get("dev_onchain_pct")),
                _sgn(rec.get("dev_usd_pct")), rec.get("kind") or "",
                ("" if rec.get("block") is None else str(int(rec["block"]))),
                (str(bh)[:HASH_KEEP] if bh else ""), rec.get("verdict") or "",
                (str(rec.get("pool") or ""))]        # [C4] alamat pool UTUH (join)


# ---------- pembuat pipa nyata (default, dipakai engine) ----------
def build_reader(meta_cache_path=None, timeout=6.0, ds_ttl_s=60.0, clock=time.time):
    """Reader nyata: RpcClient 4663 + cache metadata token + anchor ETH/USD.

    Lazy: client/anchor dibuat saat sampel pertama (bukan saat impor) supaya
    impor modul tetap murah dan aman saat offline.
    """
    from . import onchain_price as op
    from . import rpc as rpcmod
    from . import token_meta as tm

    st = {"cli": None, "meta": tm.TokenMetaCache(meta_cache_path) if meta_cache_path else None,
          "anchor": None, "anchor_ts": 0.0}

    # [K103 22/10] cross-rate utk quote 'other' — fail-open; None = perilaku lama.
    try:
        from .crossrate import CrossRate
        cross = CrossRate(op.USDG)
    except Exception:                                        # noqa: BLE001
        cross = None

    def _client():
        if st["cli"] is None:
            urls = rpcmod.load_rpc_urls()
            if not urls:
                raise rpcmod.NoHopAvailable("tidak ada hop RPC terkonfigurasi")
            cli = rpcmod.RpcClient(urls, timeout=timeout)
            cli.chain_guard()
            st["cli"] = cli
        return st["cli"]

    def _ds_pair(token):
        """Pair likuiditas terbesar DexScreener → dict (px USD, native, quote)."""
        import urllib.request
        req = urllib.request.Request(
            f"https://api.dexscreener.com/latest/dex/tokens/{token}",
            headers={"User-Agent": "trenches-regime-c3-shadow/1.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.loads(r.read().decode())
        best = None
        for p in (d.get("pairs") or []):
            if str(((p.get("baseToken") or {}).get("address", ""))).lower() != token:
                continue
            try:
                liq = float((p.get("liquidity") or {}).get("usd") or 0)
                px = float(p["priceUsd"])
                nat = float(p["priceNative"]) if p.get("priceNative") else None
            except Exception:                                # noqa: BLE001
                continue
            if best is None or liq > best["liq"]:
                best = {"liq": liq, "px": px, "native": nat,
                        "quote": str(((p.get("quoteToken") or {}).get("address", "")))}
        return best

    def _anchor():
        now = clock()
        if st["anchor"] is not None and (now - st["anchor_ts"]) <= ds_ttl_s:
            return st["anchor"]
        try:
            ds = _ds_pair(op.WETH.lower())
            if ds:
                st["anchor"], st["anchor_ts"] = ds["px"], now
        except Exception:                                    # noqa: BLE001
            pass
        return st["anchor"]

    def reader(item, view):
        tok, pool = item["token"].lower(), (item["pool"] or "").lower()
        try:
            ds = _ds_pair(tok)
        except Exception:                                    # noqa: BLE001
            ds = None
        kind = op.resolve_kind(pool)
        toks = op.pool_tokens(view, pool, kind)
        q, is_c0 = op.resolve_base_quote(kind, tok, (ds or {}).get("quote"),
                                         onchain_tokens=toks)
        dec_base = tm.fetch_token_meta(view, tok, cache=st["meta"]).decimals
        dec_quote = 18 if q == op.ZERO else tm.fetch_token_meta(view, q, cache=st["meta"]).decimals
        r = op.read_pool_price(view, pool=pool, base_token=tok, quote_addr=q,
                               dec_base=dec_base, dec_quote=dec_quote,
                               anchor_eth_usd=_anchor())
        r["ds_px_usd"] = (ds or {}).get("px")
        r["ds_px_native"] = (ds or {}).get("native")
        r["anchor"] = st["anchor"]
        # [K103 22/10] quote 'other' (bukan ETH/WETH/USDG, mis. PEPTIDES↔LLY):
        # _quote_factor None → px_usd None → FAIL 'harga kosong' (193/688 event 7d).
        # Slot0 pool TERBACA; hanya konversi USD hilang. Isi px_usd via cross-rate
        # pool (quote↔USDG) pada block pin yang sama. Shadow-only; gagal → None.
        if (r.get("px_usd") is None and r.get("px_base_in_quote") is not None
                and op.classify_quote(q) == "other" and cross is not None):
            try:
                # desimal pool cross dari rantai: v3 via pool_tokens (otoritatif)
                _m = cross.meta(q)
                if _m is not None and _m.get("token0") is None and _m["kind"] == "v3":
                    try:
                        _t = op.pool_tokens(view, _m["pool"], "v3")
                        if _t:
                            _m["token0"], _m["token1"] = _t[0], _t[1]
                    except Exception:                        # noqa: BLE001
                        pass
                _usdg_per_q = cross.usdg_per_quote(
                    q, view, read_slot0=op.read_slot0,
                    raw01_of=op.money.raw_price_from_sqrt,
                    fetch_decimals=tm.fetch_decimals,
                    pool_tokens=op.pool_tokens)
                if _usdg_per_q is not None:
                    r["px_usd"] = r["px_base_in_quote"] * _usdg_per_q
                    r["crossrate_usdg_per_quote"] = str(_usdg_per_q)
                    r["crossrate_pool"] = cross.meta(q)["pool"]
            except Exception:                                # noqa: BLE001
                pass                                         # fail-open: px_usd tetap None
        # [C4] desimal ikut record: jalur depth sisi-BASE (quote non-USDG/ETH)
        # butuh skala raw->USD tanpa panggilan RPC tambahan (sudah dibaca di atas).
        r["dec_base"] = int(dec_base)
        r["dec_quote"] = int(dec_quote)
        # [C4] urutan token versi RANTAI (dari pool_tokens) -> wajib utk depth sisi-base
        r["base_is_c0_chain"] = bool(is_c0)
        if r.get("base_is_c0") is not None:
            r["agree"] = bool(is_c0) == bool(r.get("base_is_c0"))
        return r

    return reader


def build_pin_fn(timeout=6.0):
    """pin_fn nyata: satu block-pin per pemanggilan (PinnedView)."""
    from . import rpc as rpcmod
    holder = {"cli": None}

    def pin():
        if holder["cli"] is None:
            urls = rpcmod.load_rpc_urls()
            if not urls:
                raise rpcmod.NoHopAvailable("tidak ada hop RPC terkonfigurasi")
            holder["cli"] = rpcmod.RpcClient(urls, timeout=timeout)
        return holder["cli"].pin()

    return pin


def build_default_sampler(cfg=None, path=None, enabled=None, clock=time.time):
    """Bangun sampler nyata dari config engine (dipakai run_forever).

    Satu RpcClient dibagi utk pin (dipakai semua sampel) — hemat koneksi.
    """
    from . import rpc as rpcmod

    en = (getattr(cfg, "shadow_onchain_enabled", True) if enabled is None else enabled)
    budget = float(getattr(cfg, "shadow_onchain_budget_s", DEFAULT_BUDGET_S))
    ttl = float(getattr(cfg, "shadow_onchain_ttl_s", DEFAULT_TTL_S))
    cache = getattr(cfg, "shadow_onchain_token_meta", None)
    dbud = getattr(cfg, "shadow_depth_budget_s", DEFAULT_DEPTH_BUDGET_S)
    timeout = float(getattr(cfg, "shadow_onchain_timeout_s", 6.0))
    holder = {"cli": None}
    # [K103 22/10] cross-rate utk quote 'other' — fail-open, metadata TTL di memori.
    cr_enabled = bool(getattr(cfg, "shadow_crossrate_enabled", True))
    cross = None
    if cr_enabled:
        try:
            from .crossrate import CrossRate
            cross = CrossRate(op.USDG)
        except Exception:                                    # noqa: BLE001
            cross = None                                     # fail-open: perilaku lama

    def _cli():
        if holder["cli"] is None:
            urls = rpcmod.load_rpc_urls()
            if not urls:
                raise rpcmod.NoHopAvailable("tidak ada hop RPC terkonfigurasi")
            cli = rpcmod.RpcClient(urls, timeout=timeout)
            cli.chain_guard()
            holder["cli"] = cli
        return holder["cli"]

    def pin():
        return _cli().pin()

    def depth_reader(it, view, r):
        """[C4] Kedalaman M2 + impact entry/EXIT dari replay log `Swap` (fail-closed).

        Dipakai hanya bila `shadow_depth_enabled`. Tak ada M1 di sini: pembanding
        API dilakukan offline oleh `tools/c4_depth_live.py` (satu sumber kebenaran).
        """
        from . import impact, money, pool_depth
        pool, kind = r.get("pool"), r.get("kind")
        qk = r.get("quote_kind")
        if not pool or kind not in ("v3", "v4"):
            return {"depth_err": f"pool/kind tak memadai ({kind})"}
        notional = money.D(getattr(cfg, "capital_usd", 0) or 0) if cfg is not None else money.D(0)
        usd = notional if notional > 0 else money.D(1000)
        plan = pool_depth.depth_side_plan(qk, r.get("dec_base"), r.get("px_onchain"),
                                          (it or {}).get("px_api"), r.get("anchor"))
        if plan["err"]:
            return {"depth_err": plan["err"]}
        side, dec_use, unit_usd, src_skala = plan["side"], plan["dec"], plan["unit_usd"], plan["src"]
        logs, span = pool_depth.fetch_swap_logs(_cli(), pool, kind, pin=view)
        dl = pool_depth.depth_from_logs(
            logs, kind,
            bool(r.get("base_is_c0_chain") if r.get("base_is_c0_chain") is not None
                 else r.get("base_is_c0")),
            dec_use, unit_usd, target_usd=str(usd), side=side)
        rep = pool_depth.depth_report(None, dl, target_usd=str(usd))
        emp = rep["depth_emp_usd"]
        if emp is None:
            # [K101 21/10] pool sepi (0 Swap terukur) = DATA, bukan error —
            # dulu ditulis depth_err sehingga sinyal RPC-gagal tercampur.
            return {"depth_status": "EMPTY", "n_logs": len(logs), "span": span}
        return {"depth_status": "OK", "depth_m2_usd": emp, "depth_src": "log-swap", "depth_span": span,
                "depth_n_logs": len(logs), "depth_n_points": rep["n_points"],
                "depth_n_obs": rep["n_obs"], "obs_impact_med_pct": rep["obs_impact_med_pct"],
                "impact_entry_pct": impact.impact_pct(usd, emp),
                "impact_exit_pct": impact.impact_pct(usd * money.D("1.02"), emp),
                "depth_side": side, "depth_skala_usd": src_skala,
                "depth_usd_independen": src_skala == "px_onchain",
                "depth_verdict": (("TERUKUR" if src_skala == "px_onchain" else
                                   "TERUKUR-TAPI-SKALA-TAK-INDEPENDEN")
                                  + f" (sisi {side}, skala USD={src_skala}; M1/M2 "
                                  "offline di tools/c4_depth_live.py)")}

    return OnchainShadow(reader=build_reader(meta_cache_path=cache, clock=clock,
                                             timeout=timeout),
                         pin_fn=pin, path=path, enabled=en,
                         budget_s=budget, ttl_s=ttl, clock=clock, depth_budget_s=dbud,
                         depth_reader=(depth_reader
                                       if (getattr(cfg, "shadow_depth_enabled", False) or False)
                                       else None))


build_from_config = build_default_sampler   # alias kompatibilitas


def stats_text(st):
    """Ringkas hasil jadi satu baris (utk print engine)."""
    if not st or st.get("enabled") is False:
        return "nonaktif"
    txt = (f"n={st.get('n', 0)} OK={st.get('ok', 0)} WARN={st.get('warn', 0)} "
           f"FAIL={st.get('fail', 0)} NO-DATA={st.get('no_data', 0)} "
           f"skip={st.get('skip', 0)} block={st.get('block')}")
    if st.get("elapsed_s") is not None:
        txt += f" {st['elapsed_s']}s"
    if st.get("err"):
        txt += f" | err={st['err']}"
    return txt
