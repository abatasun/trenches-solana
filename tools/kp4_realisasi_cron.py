# -*- coding: utf-8 -*-
"""Wrapper cron harian: realisasi exit K-P3/K-P4 (fill vs level trigger).

Dipakai Hermes cron (no_agent, senyap bila tak ada batch):
  - jendela = baris EXIT SETELAH run terakhir (state file)
  - tahan sampai >= 5 exit baru supaya tak mengirim laporan sampel kecil tiap hari
  - bila lapor -> state ditulis; bila ditahan -> state TIDAK ditulis (baris ikut run berikutnya)
Stdlib murni (aman dijalankan python apa pun). Read-only terhadap bot.
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from kp4_realisasi import STATE_DEF, main  # noqa: E402

MIN_N = 5

if __name__ == "__main__":
    sys.exit(main(["--state", str(STATE_DEF), "--write-state", "--quiet",
                   "--min-n", str(MIN_N)]))
