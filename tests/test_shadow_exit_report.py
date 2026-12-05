# -*- coding: utf-8 -*-
"""Tes konvensi tanda + dedupe tools/shadow_exit_report.py (13/10).

Bug yang dikunci di sini: rumus `hemat` DULU (nyata - bayangan) sehingga label
"hemat"/"menang" TERBALIK dari maksud docstring — laporan forward bisa
menyimpulkan arah yang salah. Konvensi resmi: hemat = capital*(bayangan-nyata)/100,
POSITIF = bayangan lebih baik.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from tools import shadow_exit_report as rpt


def _row(would, actual=None, rule="TR10", token16="0xabc00000000001", entry=1.0, ts=100.0):
    d = {"token16": token16, "rule": rule, "entry_px": entry, "would_pct": would,
         "ts": ts, "lane": "live"}
    if actual is not None:  # baris trigger asli TIDAK punya actual_pct (hasil join)
        d["actual_pct"] = actual
    return d


def test_hemat_positif_bila_bayangan_lebih_baik():
    """Bayangan exit -5% vs nyata -20% → bayangan hemat 15 pp = $150."""
    s = rpt._stat([_row(-5.0, -20.0)])
    assert "hemat $+150" in s
    assert "bayangan menang 1/1" in s
    assert "beda +15.0 pp" in s


def test_hemat_negatif_bila_bayangan_lebih_buruk():
    """Bayangan exit -20% vs nyata -5% → bayangan RUGI 15 pp = $-150."""
    s = rpt._stat([_row(-20.0, -5.0)])
    assert "hemat $-150" in s
    assert "bayangan menang 0/1" in s
    assert "beda -15.0 pp" in s


def test_hemat_nol_bila_sama():
    s = rpt._stat([_row(3.0, 3.0)])
    assert "hemat $+0" in s
    assert "bayangan menang 0/1" in s


def test_stat_kosong():
    assert rpt._stat([]) == "n=0"


def test_dedupe_lintas_restart_ambil_paling_awal(tmp_path):
    """Restart mengulang baris (token, rule, entry) → simpan yang PALING AWAL."""
    p = tmp_path / "shadow.jsonl"
    rows = [
        {"ts": 200.0, "token16": "0xabc00000000001", "rule": "TR8", "entry_px": 1.0,
         "would_pct": -7.0, "lane": "live"},
        {"ts": 100.0, "token16": "0xabc00000000001", "rule": "TR8", "entry_px": 1.0,
         "would_pct": -6.0, "lane": "live"},
        {"ts": 150.0, "token16": "0xabc00000000001", "rule": "NOMFE", "entry_px": 1.0,
         "would_pct": -9.0, "lane": "live"},
    ]
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    got = rpt.load_triggers(str(p))
    assert len(got) == 2
    tr8 = [g for g in got if g["rule"] == "TR8"][0]
    assert tr8["ts"] == 100.0 and tr8["would_pct"] == -6.0


def test_baris_tanpa_ts_diabaikan(tmp_path):
    p = tmp_path / "shadow.jsonl"
    with open(p, "w", encoding="utf-8") as f:
        f.write(json.dumps({"rule": "TR8"}) + "\n")
        f.write("bukan json\n")
        f.write(json.dumps({"ts": 5.0, "token16": "0xabc00000000001", "rule": "TR8",
                            "entry_px": 1.0, "would_pct": -1.0}) + "\n")
    assert len(rpt.load_triggers(str(p))) == 1


def test_join_pakai_sell_pertama_sesudah_trigger():
    closes = {"0xabc00000000001": [(50.0, -50.0, "X", 1.0), (120.0, -30.0, "X", 1.0),
                                   (300.0, -10.0, "X", 1.0)]}
    got = rpt.join([_row(-5.0, ts=100.0)], closes)
    assert got[0]["actual_pct"] == -30.0
    assert got[0]["hold_h"] == round((120.0 - 100.0) / 3600.0, 2)


def test_join_tanpa_sell_dalam_jendela():
    got = rpt.join([_row(-5.0, ts=100.0)], {})
    assert "actual_pct" not in got[0]
