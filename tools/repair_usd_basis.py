# -*- coding: utf-8 -*-
"""Reparasi baris SELL legacy yang kolom `usd`-nya dari harga BAR (basi),
bukan dari outcome live (temuan K80 + commit K54c 09/09 16:45).

Kontrak jurnal (K80): SELL → usd = CAPITAL($1000) × outcome_pct/100.
Sebelum K54c, K13b menimpa `outcome_pct` dgn harga live TAPI `usd` tetap
dihitung dari harga bar → 100 baris (semua < 09/09 16:45) melanggar kontrak,
12 di antaranya bahkan beda TANDA. Efek: journal_validator / dashboard /
trenches_audit / k17 membaca `usd` → PF & PnL terdistorsi.

Tool ini hanya menyelaraskan `usd` ke `outcome_pct` (pct = kebenaran; itu
yang dipakai laporan berjalan). `outcome_pct` TIDAK diubah.

Usage:
  python tools/repair_usd_basis.py                # dry-run (default)
  python tools/repair_usd_basis.py --apply        # tulis + backup + overlay
  python tools/repair_usd_basis.py --apply --relabel   # sekalian prefix msg
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
JOURNAL = ROOT / "logs" / "regime_journal.csv"
ARCHIVE = ROOT / "logs" / "archive"
OVERLAY = ROOT / "logs" / "regime_journal_usd_fixes.json"
CAPITAL = 1000.0
TOL = 0.5          # ambang mutlak (sama dgn _journal_write / K54c)
MIN_PCT = 1.0      # baris |pct| <= 1% diabaikan (toleransi K80)


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def expected_usd(pct: float, capital: float = CAPITAL) -> float:
    """Kontrak K80: usd SELL = capital × outcome_pct/100."""
    return capital * pct / 100.0


def is_violation(pct, usd, capital: float = CAPITAL, tol: float = TOL) -> bool:
    """True bila `usd` menyimpang dari kontrak K80 (dan |pct| > MIN_PCT)."""
    if pct is None or usd is None or abs(pct) <= MIN_PCT:
        return False
    return abs(usd - expected_usd(pct, capital)) > tol


def load_overlay() -> list:
    if OVERLAY.exists():
        try:
            return json.loads(OVERLAY.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="tulis (default: dry-run)")
    ap.add_argument("--relabel", action="store_true",
                    help="prefix msg baris terpapar dgn [FIX54c] (jejak audit)")
    ap.add_argument("--capital", type=float, default=CAPITAL)
    ap.add_argument("--journal", default=str(JOURNAL))
    a = ap.parse_args()

    jp = Path(a.journal)
    before = jp.read_bytes()
    txt = before.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(txt)))
    fields = list(rows[0].keys())

    hits = []
    for i, r in enumerate(rows):
        if (r.get("event_kind") or "").upper() != "SELL":
            continue
        pct, usd = _f(r.get("outcome_pct")), _f(r.get("usd"))
        if is_violation(pct, usd, a.capital):
            hits.append((i, r, pct, usd, expected_usd(pct, a.capital)))

    print(f"baris SELL melanggar kontrak K80: {len(hits)} / {len(rows)} baris jurnal")
    if not hits:
        print("✅ tidak ada yang perlu dikoreksi (idempoten).")
        return
    old_sum = sum(h[3] for h in hits)
    new_sum = sum(h[4] for h in hits)
    sign_bad = sum(1 for h in hits if (h[3] > 0) != (h[2] > 0))
    print(f"delta nominal kolom usd : {old_sum:+,.2f} → {new_sum:+,.2f}  ({new_sum - old_sum:+,.2f})")
    print(f"baris dgn tanda usd ≠ tanda pct (rusak): {sign_bad}")
    print("\ncontoh (10 terbaru):")
    for i, r, pct, usd, exp in sorted(hits, key=lambda h: -_f(h[1]["ts"]))[:10]:
        dt = datetime.fromtimestamp(_f(r["ts"])).strftime("%d/%m %H:%M")
        print(f"  {dt} {(r.get('symbol') or '?')[:12]:12} {(r.get('regime') or '?')[:13]:13} "
              f"pct={pct:+8.2f}% usd {usd:+9.2f} → {exp:+9.2f}  {(r.get('msg') or '')[:42]}")

    if not a.apply:
        print("\n(dry-run — tambahkan --apply utk menulis)")
        return

    ARCHIVE.mkdir(parents=True, exist_ok=True)
    bak = ARCHIVE / f"regime_journal_pre_usdfix_{datetime.now():%Y%m%d_%H%M%S}.csv"
    shutil.copy2(jp, bak)

    art = load_overlay()
    art = [x for x in art if x.get("kind") != "K54c-retro"]
    stamp = datetime.now().strftime("%d/%m")
    for i, r, pct, usd, exp in hits:
        r["usd"] = f"{exp:.2f}"
        if a.relabel and not (r.get("msg") or "").startswith("[FIX54c"):
            r["msg"] = (f"[FIX54c {stamp}] {r.get('msg') or ''}")[:200]
        art.append({"kind": "K54c-retro", "ts": _f(r["ts"]), "token": r.get("token"),
                    "symbol": r.get("symbol"), "regime": r.get("regime"),
                    "pct": pct, "usd_old": usd, "usd_new": round(exp, 2),
                    "cause": "usd dari harga bar, pct dari harga live (pra-K54c)",
                    "fixed_at": datetime.now().isoformat(timespec="seconds")})

    # tulis AMAN: engine live hanya APPEND → pertahankan baris yg nempel, ganti atomik
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    new_bytes = buf.getvalue().encode("utf-8-sig")

    after = jp.read_bytes()
    if len(after) < len(before):
        print("❌ file mengecil (engine menulis ulang?) — batal, tidak ada yg diubah")
        sys.exit(3)
    extra = after[len(before):].lstrip(b"\r\n").rstrip(b"\r\n")
    if extra:
        new_bytes += extra + b"\r\n"
        print(f"ℹ baris yg nempel selagi proses dipertahankan ({len(extra)}B)")

    tmp = jp.parent / (jp.name + ".tmp_usdfix")
    tmp.write_bytes(new_bytes)
    os.replace(tmp, jp)
    OVERLAY.write_text(json.dumps(art, indent=1), encoding="utf-8")
    print(f"\n✅ ditulis : {jp}\n✅ backup  : {bak}\n✅ overlay : {OVERLAY}")

    back = list(csv.DictReader(io.open(jp, encoding="utf-8-sig")))
    left = sum(1 for r in back if (r.get("event_kind") or "").upper() == "SELL"
               and is_violation(_f(r.get("outcome_pct")), _f(r.get("usd")), a.capital))
    print(f"verifikasi: baris {len(rows)} → {len(back)} | sisa pelanggaran K80: {left}")


if __name__ == "__main__":
    main()
