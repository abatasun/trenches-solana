# -*- coding: utf-8 -*-
"""Reparasi baris jurnal yg harga entry-nya salah satuan (temuan K96).

Kasus 0x385f4f8ae47651ce5f58f5265395a669f8281e18 (06/10, pool v4 quote AMC):
  jurnal : BUY $2.77919613 → SELL $0.01741 = -99,37% (-$993,74)
  nyata  : harga token $0.017489233 (cache GMGN, 19 detik sblm BUY)
           → -0,45% (-$4,53). SL -20% tak pernah tersentuh.
Baris dikoreksi + msg diberi prefix [ARTIFACT K96] (jejak audit, tdk dihapus).

Usage:
  python tools/repair_k96_artifact.py --token 0x385f4f8ae47651 --sell-ts 1791256803
  python tools/repair_k96_artifact.py --token 0x385f4f8ae47651 --sell-ts 1791256803 --apply
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
JOURNAL = ROOT / "logs" / "regime_journal.csv"
ARCHIVE = ROOT / "logs" / "archive"
CAPITAL = 1000.0


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def token_px_ref(token16: str):
    """(px, ts) harga token independen dari cache GMGN (0 call)."""
    from trenches.gmgn_enrich import _cache_all
    full = token16.lower()
    for k in (_cache_all() or {}):
        if k.startswith("info|") and k.split(":", 1)[-1].lower().startswith(token16.lower()):
            full = k.split(":", 1)[-1]
            break
    from trenches.gmgn_enrich import token_price_cached
    return token_price_cached(full)


def overlay_get(token16: str, sell_ts: float):
    """Cari catatan artefak sebelumnya (idempotensi: jangan pakai px exit yg sudah dikoreksi)."""
    try:
        art = ROOT / "logs" / "regime_journal_artifacts.json"
        for it in json.loads(art.read_text(encoding="utf-8")):
            if it.get("token") == token16.lower() and abs(float(it.get("sell_ts", 0)) - sell_ts) < 1:
                return it
    except Exception:
        pass
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--token", required=True, help="prefix/alamat token (mis. 0x385f4f)")
    ap.add_argument("--sell-ts", type=float, required=True)
    ap.add_argument("--entry-px", type=float, default=None,
                    help="override harga token saat BUY (kalau cache GMGN tak sezaman)")
    ap.add_argument("--exit-px", type=float, default=None,
                    help="override harga exit (dipakai saat re-run/idempoten)")
    ap.add_argument("--apply", action="store_true", help="tulis (default: dry-run)")
    ap.add_argument("--journal", default=str(JOURNAL))
    a = ap.parse_args()

    jp = Path(a.journal)
    before = jp.read_bytes()
    txt = before.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(txt)))
    fields = list(rows[0].keys())
    tok = a.token.lower()

    i_buy = i_sell = None
    for i, r in enumerate(rows):
        if not (r.get("token") or "").lower().startswith(tok):
            continue
        ts, kind = _f(r.get("ts")), (r.get("event_kind") or "").strip()
        if kind == "BUY" and ts and ts < a.sell_ts:
            if i_buy is None or ts > _f(rows[i_buy]["ts"]):
                i_buy = i
        if kind == "SELL" and ts and abs(ts - a.sell_ts) < 1:
            i_sell = i
    if i_buy is None or i_sell is None:
        print(f"❌ baris BUY/SELL tidak ketemu (token={tok}, sell_ts={a.sell_ts})")
        sys.exit(2)

    buy, sell = rows[i_buy], rows[i_sell]
    px_entry_j = _f(buy["price"])
    prev = overlay_get(tok, a.sell_ts)
    px_exit = a.exit_px or (prev or {}).get("exit_px") or _f(sell["price"])
    if a.entry_px is None and prev and prev.get("entry_px_token"):
        a.entry_px = float(prev["entry_px_token"])
    px_ref, px_ts = token_px_ref(tok)
    if a.entry_px:
        px_ref = a.entry_px
    age = abs(_f(buy["ts"]) - px_ts) / 3600.0 if px_ts else None
    print(f"BUY  ts {buy['ts']} @ ${px_entry_j}  (regime {buy['regime']})")
    print(f"SELL ts {sell['ts']} @ ${px_exit}  → jurnal {sell['outcome_pct']}% (${sell['usd']})")
    print(f"px token (GMGN) = ${px_ref} (umur cache {('%+.2fh' % age) if age is not None else 'n/a'})")
    if not px_ref:
        print("❌ px_ref tidak tersedia → pakai --entry-px"); sys.exit(2)
    if age is not None and age > 6 and not a.entry_px:
        print("⚠ cache GMGN tidak sezaman (>6j) — sebaiknya beri --entry-px manual")

    pct = (px_exit / px_ref - 1) * 100.0
    usd = CAPITAL * pct / 100.0
    inner = re.sub(r"^\[ARTIFACT K96[^\]]*\]\s*", "", sell["msg"] or "")
    note = (f"[ARTIFACT K96 {datetime.now():%d/%m} — dikoreksi, tetap dihitung] "
            f"entry_jurnal ${px_entry_j} = satuan quote pool; harga token ${px_ref} "
            f"→ outcome {pct:+.2f}% (asli {sell['outcome_pct']}%) | {inner}")
    print(f"KOREKSI → {pct:+.2f}%  (${usd:+.2f})")
    print(f"msg baru: {note[:150]}…")

    if not a.apply:
        print("\n(dry-run — tambahkan --apply utk menulis)")
        return

    ARCHIVE.mkdir(parents=True, exist_ok=True)
    bak = ARCHIVE / f"regime_journal_pre_k96_{datetime.now():%Y%m%d_%H%M%S}.csv"
    shutil.copy2(jp, bak)

    sell["price"] = f"{px_ref:.8f}"
    pct_orig = sell["outcome_pct"]
    usd_orig = sell["usd"]
    sell["outcome_pct"] = f"{pct:.2f}"
    sell["usd"] = f"{usd:.2f}"
    sell["msg"] = note[:200]
    # BUY pasangannya juga artefak (harga entry salah satuan) → koreksi + label,
    # supaya pasangan BUY→SELL di jurnal konsisten & tidak memicu flag K96 ulang.
    buy["price"] = f"{px_ref:.8f}"
    if not (buy["msg"] or "").upper().startswith("[ARTIFACT K96"):
        buy["msg"] = (f"[ARTIFACT K96 (harga entry dikoreksi dari ${px_entry_j} = "
                      f"satuan quote pool)] {buy['msg']}")[:200]

    # tulis AMAN: engine live hanya APPEND → merge baris yg nempel selama proses,
    # lalu ganti file secara atomik (os.replace). Tidak ada baris hilang.
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    new_bytes = buf.getvalue().encode("utf-8-sig")

    after = jp.read_bytes()
    if len(after) < len(before):
        print("❌ file mengecil (engine menulis ulang?) — batal, tidak ada yg diubah")
        sys.exit(3)
    extra = after[len(before):]
    if extra:
        extra = extra.lstrip(b"\r\n").rstrip(b"\r\n")
        if extra:
            new_bytes += extra + b"\r\n"
            print(f"ℹ baris yg nempel selagi proses dipertahankan ({len(extra)}B)")

    tmp = jp.parent / (jp.name + ".tmp_k96")
    tmp.write_bytes(new_bytes)
    os.replace(tmp, jp)
    print(f"\n✅ ditulis: {jp}\n✅ backup : {bak}")

    # overlay artefak (dokumentasi mesin-baca, journal tetap sumber asli)
    art = ROOT / "logs" / "regime_journal_artifacts.json"
    arr = []
    if art.exists():
        try:
            arr = json.loads(art.read_text(encoding="utf-8"))
        except Exception:
            arr = []
    arr = [x for x in arr
           if not (x.get("token") == tok and abs(float(x.get("sell_ts", 0)) - a.sell_ts) < 1)]
    arr.append({"token": tok, "sell_ts": a.sell_ts, "tag": "K96",
                "entry_px_journal": px_entry_j, "entry_px_token": px_ref,
                "exit_px": px_exit, "pct_journal": pct_orig, "usd_journal": usd_orig,
                "pct_corrected": round(pct, 2), "usd_corrected": round(usd, 2),
                "fixed_at": datetime.now().isoformat(timespec="seconds")})
    art.write_text(json.dumps(arr, indent=1), encoding="utf-8")
    print(f"✅ overlay artefak: {art}")

    # verifikasi baca balik
    back = list(csv.DictReader(io.open(jp, encoding="utf-8-sig")))
    r = back[i_sell]
    print(f"verifikasi baris {i_sell}: {r['event_kind']} ${r['price']} "
          f"{r['outcome_pct']}% (${r['usd']}) | {r['msg'][:70]}…")
    print(f"verifikasi jumlah baris: {len(rows)} → {len(back)}")


if __name__ == "__main__":
    main()
