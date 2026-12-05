# -*- coding: utf-8 -*-
"""Tes K102: bar basi (FIX55 continue) tetap memanggil _c3_sample utk posisi.

Bukti bug: PEPTIDES 0x52f380 (posisi live, bar 17j) 0 rec shadow post-restart —
kedua call-site C3 (after on_bar / after exit-block) terlewat karena 'continue'
di jalur FIX55c dieksekusi sebelum keduanya.
"""
import json
import sys
import time
from pathlib import Path
from unittest.mock import patch as _mpatch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))


def test_k102_engine_tidak_rusak_import():
    """Smoke: engine.py valid & _c3_sample masih ada (patch K102 nyambung)."""
    from regime import engine
    assert callable(engine._c3_sample)
    src = Path(engine.__file__).read_text(encoding="utf-8")
    # call-site K102 ada di jalur FIX55c (sebelum continue)
    assert "K102" in src
    seg = src[src.index("[K102"):src.index("[K102") + 700]
    assert "_c3_sample(token, meta, st, ev=None, cycle=_cycle_no)" in seg
    # K102 harus SEBELUM 'continue' berikutnya
    idx_k102 = src.index("[K102")
    idx_cont = src.index("continue", idx_k102)
    assert idx_cont > idx_k102 and idx_cont - idx_k102 < 400
