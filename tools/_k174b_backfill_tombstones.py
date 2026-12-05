# -*- coding: utf-8 -*-
"""K174b (15/11) — backfill klasifikasi tombstone prune (cache-only, idempotent).

Konteks: laporan manual 15/11 menunjukkan 196 tombstone sejarah terbagi
188 fetch-gagal (kelas false-prune yang K173 selamatkan) vs 8 launchpad
pre-migration (prune SAH, K174). Script ini bikin/refresh
logs/regime_tombstones_classified.json dari 2 file sumber lokal:
  1. logs/regime_prune_tombstones.json  (unclassified: addr -> {ts, symbol})
  2. data/gmgn_cache_info.json          (token-info GMGN, key info|<chain>:<addr>)

Aturan klasifikasi = is_pre_migration() K174, mode cache-only:
  - launchpad + migrated_pool kosong   -> launchpad belum migrasi (prune SAH)
  - selainnya / tanpa info cache       -> 3x fetch gagal, tanpa posisi (fail-open
    ke alasan lama — sejalan dgn perilaku engine fail-open).

Jaringan: 0 call. Idempotent: jalankan ulang kapan pun tombstone nambah; entri
K174 live (reason_src != backfill) TIDAK ditimpa.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

REASON_PREMIG = "launchpad belum migrasi (bonding curve, tanpa pool DEX)"
REASON_FAIL = "3x fetch gagal, tanpa posisi"

BOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOMBSTONES = os.path.join(BOT, "logs", "regime_prune_tombstones.json")
CACHE_INFO = os.path.join(BOT, "data", "gmgn_cache_info.json")
OUT = os.path.join(BOT, "logs", "regime_tombstones_classified.json")
CHAIN = "robinhood"


def _load(path):
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def classify_from_info(info):
    """Sumber kebenaran sama dgn gmgn_enrich.is_pre_migration(), input dict info.

    None = info tidak tersedia -> fail-open ke alasan lama (REASON_FAIL),
    konsisten dgn perilaku engine (yang lama memang 3x-fetch-gagal).
    """
    if not info:
        return REASON_FAIL
    lp = str(info.get("launchpad_platform") or info.get("launchpad") or "").strip()
    mp = str(info.get("migrated_pool") or "").strip()
    if lp and not mp:
        return REASON_PREMIG
    return REASON_FAIL


def main():
    raw = _load(TOMBSTONES)
    cache = _load(CACHE_INFO)
    cls = _load(OUT)  # idempotent: entri existing dipertahankan

    kept, backfilled, premig, fail = 0, 0, 0, 0
    for addr, ent in raw.items():
        prev = cls.get(addr)
        if prev and prev.get("reason_src") == "backfill":
            # refresh juga — cache bisa makin lengkap; klasifikasi deterministik
            pass
        if prev and prev.get("reason_src") != "backfill":
            cls[addr] = prev  # entri K174 live (reason asli engine) tak disentuh
            if prev.get("reason") == REASON_PREMIG:
                premig += 1
            else:
                fail += 1
            kept += 1
            continue
        ck = f"info|{CHAIN}:{addr.lower()}"
        ent_cache = cache.get(ck) or {}
        reason = classify_from_info(ent_cache.get("data"))
        cls[addr] = {
            "ts": ent.get("ts"),
            "symbol": ent.get("symbol"),
            "reason": reason,
            "reason_src": "backfill",
        }
        backfilled += 1
        if reason == REASON_PREMIG:
            premig += 1
        else:
            fail += 1

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(cls, fh, ensure_ascii=False, indent=1)

    total = kept + backfilled
    print(f"tombstone : {total}")
    print(f"  kept    : {kept} (reason asli K174 live, tak ditimpa)")
    print(f"  backfill: {backfilled} (0 call jaringan)")
    print(f"pre-mig   : {premig} ({premig * 100.0 / total:.0f}%)" if total else "pre-mig   : 0")
    print(f"fetch-gagal: {fail} ({fail * 100.0 / total:.0f}%)" if total else "fetch-gagal: 0")
    print(f"out       : {OUT}")


if __name__ == "__main__":
    main()
