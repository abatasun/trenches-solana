# -*- coding: utf-8 -*-
"""crossrate.py — K103: px_usd utk quote 'other' via cross-rate pool quote/USDG.

Latar (21-22/10): 193/688 event shadow 7d punya quote bukan ETH/WETH/USDG
('other', mis. PEPTIDES↔LLY) → `_quote_factor` None → `px_usd=None` → verdict
FAIL 'harga kosong', padahal slot0 pool TERBACA dan px_base_in_quote tersedia.
Cross-rate terbukti akurat (probe-7): PEPTIDES 0.00010931 vs DS 0.0001089
(dev 0,38% < ambang HARD 1%).

Ketentuan:
- SHADOW-ONLY: hasil hanya mengisi kolom px_onchain/dev_* di jurnal shadow.
  TIDAK menyentuh gate/keputusan. Gagal apa pun → None (fail-closed seperti dulu).
- Rate USDG-per-quote diambil dari pool (token_quote, USDG) TERBESAR likuiditas
  versi DexScreener, dibaca slot0 pada block pin yang SAMA dgn sampel harga.
- Cache TTL (default 900s) per quote-addr utk metadata (pool terpilih, decimals);
  HARGA tidak di-cache (selalu dibaca fresh per flush, block-pinned).
"""

from __future__ import annotations

import json
import time
import urllib.request
from decimal import Decimal
from pathlib import Path

DS_URL = "https://api.dexscreener.com/latest/dex/tokens/{addr}"
CHAIN = "robinhood"
META_TTL_S = 900.0


class CrossRate:
    """USDG-per-token untuk quote 'other'; metadata via DS, harga via slot0."""

    def __init__(self, usdg_addr, meta_ttl_s=META_TTL_S, clock=time.time,
                 ds_fetch=None, timeout_http=10.0):
        self.usdg = str(usdg_addr).lower()
        self.meta_ttl_s = float(meta_ttl_s)
        self.clock = clock
        self._ds_fetch = ds_fetch or self._ds_fetch_default
        self.timeout_http = float(timeout_http)
        # addr -> {"pool","kind","dec","base_is_c0","ts"} (metadata; TTL)
        self._meta = {}
        # counters (untuk log/observability, tidak untuk keputusan)
        self.stats = {"lookup": 0, "hit": 0, "miss": 0, "fail": 0}

    # ---------- metadata (DS, TTL) ----------
    def _ds_fetch_default(self, addr):
        url = DS_URL.format(addr=addr)
        req = urllib.request.Request(url, headers={"User-Agent": "regime-crossrate/1.0"})
        with urllib.request.urlopen(req, timeout=self.timeout_http) as r:
            return json.loads(r.read().decode())

    def _pick_pool(self, addr):
        """Pair (addr↔USDG) terbesar likuiditas di CHAIN. Return dict meta / None."""
        try:
            j = self._ds_fetch(addr)
        except Exception:                                    # noqa: BLE001
            return None
        best = None
        for p in (j.get("pairs") or []):
            if (p.get("chainId") or "") != CHAIN:
                continue
            q = str(((p.get("quoteToken") or {}).get("address")) or "").lower()
            b = str(((p.get("baseToken") or {}).get("address")) or "").lower()
            usdg = self.usdg
            if usdg not in (q, b) or addr.lower() not in (q, b):
                continue
            try:
                liq = float(((p.get("liquidity") or {}).get("usd")) or 0)
            except Exception:                                # noqa: BLE001
                continue
            if best is None or liq > best["liq"]:
                best = {"liq": liq,
                        "pair": str(p.get("pairAddress") or "").lower(),
                        "labels": p.get("labels") or [],
                        "token0": None, "token1": None}
                # v3: token0/token1 dari DS base/quote TIDAK otoritatif (urutan
                # address), tapi cukup sbg hint; pengesahan tetap pakai aturan
                # addr-order di usdg_per_quote. (v3 RH praktiknya sudah urut.)
        if not best or not best["pair"]:
            return None
        pair = best["pair"]
        # kind dari panjang: 66=v4, 42=v3 (satu sumber kebenaran dgn onchain_price)
        n = len(pair) - 2
        if pair.startswith("0x") and n == 64:
            kind = "v4"
        elif pair.startswith("0x") and n == 40:
            kind = "v3"
        else:
            return None
        # token0/token1 tersimpan (v3 dari rantai saat pertama dipakai; v4 = None
        # → dec tak terbaca → fail-open None, sesuai desain onchain_price.pool_tokens)
        return {"pool": pair, "kind": kind, "ts": self.clock(),
                "token0": best.get("token0"), "token1": best.get("token1")}

    def meta(self, addr):
        """Metadata pool cross utk `addr` (TTL); None bila tak ketemu."""
        a = str(addr).lower()
        now = self.clock()
        hit = self._meta.get(a)
        if hit is not None and (now - hit["ts"]) <= self.meta_ttl_s:
            self.stats["hit"] += 1
            return hit
        self.stats["miss"] += 1
        m = self._pick_pool(a)
        if m is None:
            return None
        self._meta[a] = m
        return m

    # ---------- harga ----------
    def usdg_per_quote(self, quote_addr, view, read_slot0, raw01_of,
                       fetch_decimals=None, pool_tokens=None):
        """USDG per 1 quote-token (Decimal) pada block pin `view`.

        `read_slot0(view, pool, kind)`, `raw01_of(sqrt)` dan `pool_tokens`
        disuntik agar modul ini bebas siklus impor.
        Desimal pool cross dibaca dari rantai via `fetch_decimals(view, addr)`
        (injeksi; tanpa itu → None, fail-open). Fail → None.
        """
        self.stats["lookup"] += 1
        m = self.meta(quote_addr)
        if m is None:
            self.stats["fail"] += 1
            return None
        try:
            sqrt, _tick, _lp = read_slot0(view, m["pool"], m["kind"])
        except Exception:                                    # noqa: BLE001
            self.stats["fail"] += 1
            return None
        try:
            raw01 = Decimal(raw01_of(sqrt))       # price token0-in-token1 (RAW units)
        except Exception:                                    # noqa: BLE001
            self.stats["fail"] += 1
            return None
        # [K103-fix 22/10] faktor desimal: raw01 = amount1_raw/amount0_raw;
        # harga manusia = raw01 * 10^(dec0-dec1). Desimal dari rantai (fail-open:
        # tanpa penyuplai decimals → None, JANGAN asumsi 18 — USDG dec=6, bukti probe-6).
        # token0/token1 di-resolve DARI RANTAI saat pertama usdg_per_quote (v3),
        # v4 = tak terurai → None (fail-open, konsisten onchain_price.pool_tokens).
        dec0 = dec1 = None
        if fetch_decimals is not None:
            try:
                if m.get("token0") is None and m["kind"] == "v3" and pool_tokens is not None:
                    _t = pool_tokens(view, m["pool"], "v3")
                    if _t:
                        m["token0"], m["token1"] = str(_t[0]).lower(), str(_t[1]).lower()
                if m.get("token0") and m.get("token1"):
                    dec0 = fetch_decimals(view, m["token0"])
                    dec1 = fetch_decimals(view, m["token1"])
            except Exception:                                # noqa: BLE001
                dec0 = dec1 = None
        if dec0 is None or dec1 is None:
            self.stats["fail"] += 1
            return None
        raw01 = raw01 * (Decimal(10) ** (int(dec0) - int(dec1)))
        # Orientasi: USDG=currency0 alami karena alamat kecil, TAPI jangan diasumsikan —
        # penentu: ds_side tak tersedia di sini, jadi gunakan aturan v3/v4:
        # caller menyuplai `quote_is_c0` via meta bila diketahui; default: int-addr
        # (v4: currency0 < currency1; v3: token0 < token1 di praktik RH karena
        # pool dibuat engine-standar). Deviasi terdeteksi via sanity di reader.
        c0_is_usdg = int(self.usdg, 16) < int(str(quote_addr).lower(), 16)
        if c0_is_usdg:
            # raw01 (setelah faktor dec) = token0(USDG) dalam token1(quote)
            px_usdg_per_quote_in_quote = raw01
            if px_usdg_per_quote_in_quote == 0:
                self.stats["fail"] += 1
                return None
            # bukti live LLY/USDG: USDG-dalam-LLY=7.85e-4 → USDG-per-LLY=1/7.85e-4=1274 ✓
            return Decimal(1) / px_usdg_per_quote_in_quote
        # quote=c0: raw01 = token0(quote) dalam token1(USDG) = USDG per quote langsung
        return raw01
