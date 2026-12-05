# -*- coding: utf-8 -*-
"""C5 — REKONSILIASI harga pool vs fill (READ-ONLY, tanpa broadcast).

  A. REPRO  : sampel shadow C3 dibaca ULANG pada block yang tercatat.
              Dev harus ~0 -> membuktikan sampel bisa diaudit dari rantai.
  B. FILL   : baris jurnal ber-`onchain_block` -> harga FILL vs harga POOL di block itu
              (+ jalur harga N-Δ..N+Δ). Fill di luar jalur = harga mustahil.

Jalankan: ..\\eth-usdc-base-bot\\.venv\\Scripts\\python.exe -X utf8 tools\\c5_recon.py [n_repro]
Analisis-saja: tidak menulis jurnal, tidak mengubah state bot.
"""
from __future__ import annotations

import csv
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for p in (str(REPO), str(REPO / "src")):
    if p not in sys.path:
        sys.path.insert(0, p)
os.chdir(REPO)

from regime import money, onchain_price as op, recon, rpc as rpcmod, token_meta  # noqa: E402

JOURNAL = REPO / "logs" / "regime_journal.csv"
SHADOW = REPO / "logs" / "regime_onchain_shadow.jsonl"
PHANTOM = "0x385f4f"
DELTA = 300          # blok untuk jalur harga N-Δ..N+Δ


def load_shadow():
    rows = []
    with open(SHADOW, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def ctx_of(rec):
    """(pool, kind, quote_addr, dec_quote, anchor) dari satu record shadow."""
    qkind = rec.get("quote_kind")
    quote_addr = op.USDG if qkind == "usdg" else op.ZERO
    dec_quote = 6 if qkind == "usdg" else 18
    anchor = money.D(rec.get("anchor_eth_usd") or 0)
    return rec["pool"].lower(), rec.get("kind"), quote_addr, dec_quote, anchor


def read_px(cli, block, rec, dec_base=None):
    """Harga USD pool pada `block` (int) memakai konteks record shadow -> (px_usd, pool, kind)."""
    pool, kind, quote_addr, dec_quote, anchor = ctx_of(rec)
    pin = cli.block_pin(hex(int(block)))
    view = rpcmod.PinnedView(cli, pin)
    db = dec_base if dec_base is not None else token_meta.fetch_decimals(view, rec["token"])
    r = op.read_pool_price(view, pool, rec["token"], quote_addr, db, dec_quote, anchor)
    return r.get("px_usd"), pool, kind


def main():
    n_repro = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    cli = rpcmod.RpcClient.from_env(timeout=12.0)
    print(f"hops={cli.hop_count} chain={cli.chain_guard()}")
    out = {"ts": time.time(), "repro": [], "fill": []}

    # ---------------------------------------------------------------- A. REPRO
    print("\n=== A. REPRO sampel C3 (baca ulang pada block tercatat) ===")
    print(f"{'symbol':<12}{'kind':<5}{'block':>10} {'px_catat':>13} {'px_ulang':>13} {'dev%':>10}  verdict")
    shadow = [r for r in load_shadow() if r.get("block") and r.get("px_onchain")
              and r.get("kind") in ("v3", "v4") and r.get("quote_kind") in ("eth", "usdg")]
    for rec in shadow[-n_repro:]:
        item = {"symbol": rec.get("symbol"), "pool": rec["pool"], "kind": rec.get("kind"),
                "block": rec["block"], "px_recorded": str(rec["px_onchain"])}
        try:
            px, pool, kind = read_px(cli, rec["block"], rec)
            v = recon.repro_verdict(rec["px_onchain"], px)
            item.update({"px_reread": str(px), "pool_reread": pool, "kind_reread": kind,
                         "dev_pct": None if v["dev_pct"] is None else str(v["dev_pct"]),
                         "verdict": v["verdict"], "ok": v["ok"], "reasons": v["reasons"]})
            d = "-" if v["dev_pct"] is None else f"{float(v['dev_pct']):+.6f}"
            print(f"{str(item['symbol'])[:11]:<12}{item['kind']:<5}{item['block']:>10} "
                  f"{float(item['px_recorded']):>13.8g} {float(px):>13.8g} {d:>10}  {v['verdict']}")
        except Exception as e:                                    # noqa: BLE001
            item.update({"verdict": f"ERR {type(e).__name__}", "ok": False, "reasons": [str(e)]})
            print(f"{str(item['symbol'])[:11]:<12}{item.get('kind',''):<5}{item['block']:>10} ERR {type(e).__name__}: {str(e)[:60]}")
        out["repro"].append(item)
    s = recon.summarize(out["repro"])
    print(f"-> repro: n={s['n']} ok={s['n_ok']} {s['verdict']}")

    # ----------------------------------------------------------------- B. FILL
    print("\n=== B. FILL jurnal vs pool pada block baris ===")
    # Catatan: kolom `token` di jurnal TERPOTONG 16 char (warisan C2) -> cocokkan prefiks,
    # dan buang prefiks yang ambigu (dua token beda berbagi 8 byte pertama).
    tok2rec, ambigu = {}, set()
    for rec in shadow:
        key = (rec.get("token") or "").lower()[:18]
        if not key:
            continue
        if key in tok2rec and (tok2rec[key].get("token") or "").lower() != (rec.get("token") or "").lower():
            ambigu.add(key)
        tok2rec.setdefault(key, rec)
    for k in ambigu:
        tok2rec.pop(k, None)
    print(f"map token: {len(tok2rec)} prefiks unik (ambigu dibuang: {len(ambigu)})")
    fills = []
    with open(JOURNAL, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            if (row.get("onchain_block") or "").strip() and (row.get("px_onchain") or "").strip():
                if PHANTOM in (row.get("token") or "").lower():
                    continue
                fills.append(row)
    print(f"baris jurnal ber-onchain: {len(fills)}")
    print(f"{'ts':<20}{'sym':<10}{'kind':<5}{'block':>10} {'fill':>12} {'pool':>12} {'dev%':>9} "
          f"{'jalurN-Δ..N+Δ':>18}  verdict")
    for row in fills[-60:]:
        rec = tok2rec.get((row.get("token") or "").lower()[:18])
        if not rec:
            full = (row.get("token") or "").lower()[:18]
            rec = next((r for r in shadow
                        if (r.get("token") or "").lower().startswith(full) and full), None)
        it = {"ts": row.get("ts"), "symbol": row.get("symbol"), "token": row.get("token"),
              "kind": row.get("onchain_kind"), "block": row.get("onchain_block"),
              "fill": row.get("price"), "px_onchain": row.get("px_onchain")}
        if not rec:
            it["verdict"] = "TAK-BISA"
            it["reasons"] = ["token tak ada di map shadow -> pool tak diketahui"]
            out["fill"].append(it)
            continue
        fv = recon.fill_verdict(row.get("price"), row.get("px_onchain"))
        it.update({"fill_verdict": fv["verdict"], "dev_pct": None if fv["dev_pct"] is None else str(fv["dev_pct"]),
                   "clamp_px": None if fv["clamp_px"] is None else str(fv["clamp_px"]), "ok": fv["ok"]})
        path_lo = path_hi = None
        try:
            b = int(str(row["onchain_block"]))
            pxN, _, _ = read_px(cli, b, rec)
            pxA, _, _ = read_px(cli, b + DELTA, rec)
            pxB, _, _ = read_px(cli, b - DELTA, rec)
            seq = [x for x in (pxB, pxN, pxA)]
            it.update({"path": [str(x) for x in seq]})
            pv = recon.path_verdict(row.get("price"), seq)
            it.update({"path_verdict": pv["verdict"], "path_ok": pv["ok"]})
            path_lo, path_hi = pv["lo"], pv["hi"]
        except Exception as e:                                    # noqa: BLE001
            it.update({"path_verdict": f"ERR {type(e).__name__}", "path_ok": False})
        it["verdict"] = fv["verdict"] if it.get("path_verdict") in ("OK", None) else \
            f"{fv['verdict']}/{it['path_verdict']}"
        d = "-" if fv["dev_pct"] is None else f"{float(fv['dev_pct']):+.4f}"
        jalur = "-" if path_lo is None else f"{float(path_lo):.6g}..{float(path_hi):.6g}"
        print(f"{str(it['ts'])[:19]:<20}{str(it['symbol'])[:9]:<10}{str(it['kind'])[:4]:<5}"
              f"{str(it['block'])[:10]:>10} {float(it['fill'] or 0):>12.8g} "
              f"{float(it['px_onchain'] or 0):>12.8g} {d:>9} {jalur:>18}  {it['verdict']}")
        out["fill"].append(it)

    fs = recon.summarize(out["fill"])
    print(f"-> fill: n={fs['n']} ok={fs['n_ok']} {fs['verdict']}")
    print(f"   path: {Counter(x.get('path_verdict') for x in out['fill'])}")
    stamp = time.strftime("%Y%m%d_%H%M")
    path = REPO / "logs" / f"c5_recon_{stamp}.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"\nbukti mentah -> {path}")


if __name__ == "__main__":
    main()
