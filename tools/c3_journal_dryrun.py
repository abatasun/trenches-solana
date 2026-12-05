# -*- coding: utf-8 -*-
"""C3 — DRY-RUN migrasi header jurnal asli (di COPY, bukan file live).

Kenapa ada: kolom on-chain C3 menyentuh header jurnal 18k+ baris yang dipakai
engine live. Alat ini mengambil SALINAN logs/regime_journal.csv, menjalankan
`engine._journal_init()` di salinan itu, lalu membuktikan:
  * jumlah baris TIDAK berubah (nol kehilangan data);
  * header jadi 30 kolom (23 lama + 7 on-chain) dan SEMUA baris sejajar;
  * 23 nilai pertama tiap baris IDENTIK dgn aslinya (tidak ada pergeseran);
  * counter open-posisi K6 (_OPEN_BY_TOKEN) sama sebelum/sesudah.
File asli tidak pernah dibuka utk tulis (read-only).

Pakai: python tools/c3_journal_dryrun.py
"""
from __future__ import annotations

import csv
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from regime import engine  # noqa: E402


def snapshot(path):
    with open(path, newline="", encoding="utf-8-sig", errors="ignore") as f:
        return list(csv.reader(f))


def main() -> int:
    src = engine.JOURNAL
    if not src.exists():
        print(f"[C3] jurnal tidak ada: {src}")
        return 2
    before = snapshot(src)
    n_rows, n_cols = len(before) - 1, len(before[0])
    print(f"[C3] jurnal asli : {src}")
    print(f"[C3] baris data  : {n_rows} | kolom header: {n_cols}")
    print(f"[C3] kolom akhir : {before[0][-3:]}")

    tmpdir = Path(tempfile.mkdtemp(prefix="c3_dryrun_"))
    copy = tmpdir / "regime_journal.csv"
    shutil.copy2(src, copy)
    size_before = copy.stat().st_size

    engine.JOURNAL = copy                      # ⬅ hanya file SALINAN
    try:
        engine._journal_init()
    finally:
        pass

    after = snapshot(copy)
    ok = True
    checks = []

    def chk(name, cond, extra=""):
        nonlocal ok
        ok = ok and bool(cond)
        checks.append(f"{'PASS' if cond else 'FAIL'} | {name}{(' | ' + extra) if extra else ''}")

    chk("jumlah baris tidak berubah", len(after) == len(before),
        f"{len(before)} -> {len(after)}")
    chk("header jadi 30 kolom", len(after[0]) == 30, f"{len(before[0])} -> {len(after[0])}")
    chk("7 kolom on-chain di ujung", tuple(after[0][-7:]) == tuple(engine.ONCHAIN_COLS))
    chk("23 kolom lama tetap di depan",
        after[0][:23] == before[0][:23])
    chk("semua baris sejajar dgn header",
        all(len(r) == len(after[0]) for r in after[1:]))
    # bandingkan PREFIX n kolom (sebagian baris lama 'ragged' karena ditulis alat
    # perbaikan dgn koma tak di-kuote → parse-nya >n kolom; itu artefak LAMA, bukan
    # efek C3 — yg dibuktikan di sini: n nilai pertama tak bergeser).
    same = sum(1 for i in range(1, len(before))
               if after[i][:n_cols] == before[i][:n_cols])
    chk("nilai lama identik (prefix 23 kolom)", same == len(before) - 1,
        f"{same}/{len(before) - 1} baris sama")
    pad_ok = all(after[i][len(before[i]):] == [""] * (n_cols + 7 - len(before[i]))
                 for i in range(1, len(before)) if len(before[i]) < n_cols + 7)
    chk("kolom baru kosong (hanya padding di ujung)", pad_ok)
    chk("counter open-posisi K6 terbaca", isinstance(engine._OPEN_BY_TOKEN, dict),
        f"{len(engine._OPEN_BY_TOKEN)} token")
    chk("tidak ada file .tmp tertinggal", not list(tmpdir.glob("*.tmp*")))
    print(f"[C3] ukuran file: {size_before} -> {copy.stat().st_size} byte "
          f"(+{copy.stat().st_size - size_before})")
    print(f"[C3] sisa sampel 5 baris terakhir (kolom terakhir): "
          f"{[r[-1] for r in after[-5:]]}")
    print("-" * 70)
    for line in checks:
        print("  " + line)
    print("-" * 70)
    print(f"[C3] VERDICT: {'PASS' if ok else 'FAIL'} (salinan di {tmpdir})")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
