# -*- coding: utf-8 -*-
"""Tes C5 — recon.py (murni, offline, deterministik)."""
from regime import money, recon


def test_dev_pct_dasar_dan_fail_closed():
    assert recon.dev_pct("101", "100") == money.D("1")
    assert recon.dev_pct("99", "100") == money.D("-1")
    assert recon.dev_pct(None, "100") is None
    assert recon.dev_pct("100", None) is None
    assert recon.dev_pct("0", "100") is None
    assert recon.dev_pct("-5", "100") is None
    assert recon.dev_pct("bukan-angka", "100") is None
    assert recon.dev_pct("100", "100") == money.D(0)


# ------------------------------------------------------------------- repro
def test_repro_identik():
    v = recon.repro_verdict("1.0", "1.0")
    assert v["ok"] is True and v["verdict"] == "IDENTIK" and v["dev_pct"] == money.D(0)


def test_repro_beda_di_atas_toleransi():
    v = recon.repro_verdict("1.0", "1.0002")           # 0,02% > 0,01%
    assert v["ok"] is False and v["verdict"] == "BEDA" and v["reasons"]


def test_repro_dalam_toleransi():
    v = recon.repro_verdict("1.0", "1.00005")          # 0,005% <= 0,01%
    assert v["ok"] is True and v["verdict"] == "IDENTIK"


def test_repro_tak_bisa():
    v = recon.repro_verdict(None, "1.0")
    assert v["ok"] is False and v["verdict"] == "TAK-BISA"


# -------------------------------------------------------------------- fill
def test_fill_ok_dalam_toleransi():
    v = recon.fill_verdict("1.005", "1.0")             # 0,5% <= 1,0%
    assert v["ok"] is True and v["verdict"] == "OK" and v["clamp_px"] == money.D("1.005")


def test_fill_suspect_menyimpang():
    v = recon.fill_verdict("1.05", "1.0")              # 5% > 1,0%
    assert v["ok"] is False and v["verdict"] == "SUSPECT"
    assert v["clamp_px"] == money.D("1.0")             # clamp ke harga pool


def test_fill_guard_a_clamp_median():
    v = recon.fill_verdict("5.0", "4.9", median_px_hist="1.0")
    assert v["ok"] is False and v["verdict"] == "SUSPECT"
    assert v["clamp_px"] == money.D("1.0")             # > 3x median -> clamp median
    assert "guard A" in v["reasons"][0]


def test_fill_guard_a_tidak_aktif_di_bawah_3x_median():
    v = recon.fill_verdict("2.9", "2.9", median_px_hist="1.0")
    assert v["ok"] is True and v["verdict"] == "OK"


def test_fill_tak_bisa():
    assert recon.fill_verdict("1.0", None)["verdict"] == "TAK-BISA"
    assert recon.fill_verdict(None, "1.0")["verdict"] == "TAK-BISA"


# -------------------------------------------------------------------- path
def test_path_ok_di_dalam_rentang():
    v = recon.path_verdict("1.0", ["0.99", "1.01", "1.0"])
    assert v["ok"] is True and v["verdict"] == "OK"
    assert v["lo"] == money.D("0.99") and v["hi"] == money.D("1.01")


def test_path_di_luar_jalur():
    v = recon.path_verdict("1.2", ["0.99", "1.01"])
    assert v["ok"] is False and v["verdict"] == "DI-LUAR-JALUR"


def test_path_batas_toleransi_masuk():
    # fill tepat di batas bawah toleransi 0,5% -> masih OK
    v = recon.path_verdict("0.98505", ["0.99", "1.01"])
    assert v["ok"] is True and v["verdict"] == "OK"


def test_path_jalur_kurang():
    assert recon.path_verdict("1.0", ["1.0"])["verdict"] == "TAK-BISA"
    assert recon.path_verdict(None, ["1.0", "1.0"])["verdict"] == "TAK-BISA"


# ---------------------------------------------------------------- summarize
def test_summarize_hitung_dan_terburuk():
    items = [{"ok": True, "verdict": "OK", "dev_pct": money.D("0.5")},
             {"ok": False, "verdict": "SUSPECT", "dev_pct": money.D("-7.5")},
             {"ok": True, "verdict": "OK", "dev_pct": None},
             "bukan-dict"]
    s = recon.summarize(items)
    assert s["n"] == 3 and s["n_invalid"] == 1 and s["n_ok"] == 2
    assert s["verdict"] == {"OK": 2, "SUSPECT": 1}
    assert s["worst_abs_dev_pct"] == money.D("7.5")
    assert s["worst"]["verdict"] == "SUSPECT"


def test_summarize_kosong():
    s = recon.summarize([])
    assert s["n"] == 0 and s["n_ok"] == 0 and s["worst"] is None
