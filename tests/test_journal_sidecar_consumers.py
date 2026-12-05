# -*- coding: utf-8 -*-
"""[09/10] Tes regresi: konsumen jurnal WAJIB sidecar-aware (usd -> usd_real).

Bug yang dicegah: baris SELL phantom (usd as-written ratusan ribu, usd_real 0)
terhitung sebagai profit di kanal yang menjumlahkan kolom `usd`.
Konteks: 0x385f4f ts=1791525401 usd_as_written=235154.19 -> usd_real=0.0
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(r"D:/bots/trenches-playbook-bot")
TOOLS = ROOT / "tools"
PY = str(Path(r"D:/bots/eth-usdc-base-bot/.venv/Scripts/python.exe"))
PHANTOM_TS = 1791525401
PHANTOM_TOK = "0x385f4f8ae47651"
PHANTOM_USD = 235154.19


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def jsc():
    return _load("journal_sidecar_t", TOOLS / "journal_sidecar.py")


def test_sidecar_memuat_baris_koreksi(jsc):
    corr = jsc.load_corrections()
    assert len(corr) >= 6, "sidecar harus berisi >=6 koreksi"
    assert (PHANTOM_TS, PHANTOM_TOK) in corr
    assert corr[(PHANTOM_TS, PHANTOM_TOK)] == 0.0


def test_usd_real_override_dan_fail_safe(jsc):
    corr = jsc.load_corrections()
    assert jsc.usd_real(corr, PHANTOM_TS, PHANTOM_TOK, PHANTOM_USD) == 0.0
    # baris tanpa koreksi -> as-written (jangan diubah)
    assert jsc.usd_real(corr, 123, "0xdeadbeef", -150.5) == -150.5
    # sidecar hilang -> no-op
    assert jsc.load_corrections(str(TOOLS / "_tidak_ada_.csv")) == {}
    assert jsc.usd_real({}, PHANTOM_TS, PHANTOM_TOK, PHANTOM_USD) == PHANTOM_USD


def test_gate_ablation_tanpa_phantom(jsc):
    ga = _load("gate_ablation_t", TOOLS / "gate_ablation.py")
    tr = ga.load()
    assert tr, "loader harus mengembalikan trade"
    assert all(t["usd"] != PHANTOM_USD for t in tr), "phantom masih lolos gate_ablation"
    # total PnL abs harus kecil (bukan ratusan ribu)
    tot = sum(t["usd"] for t in tr)
    assert abs(tot) < 100_000, f"total PnL janggal: {tot}"


def test_k91_forward_tanpa_phantom():
    p = subprocess.run([PY, "-X", "utf8", str(TOOLS / "k91_forward.py")],
                       capture_output=True, text=True, timeout=300, cwd=str(ROOT))
    out = (p.stdout or "") + (p.stderr or "")
    assert p.returncode == 0, out
    assert "234605" not in out and "235154" not in out, "phantom masih muncul di k91_forward"
    assert "PF=263.79" not in out, "PF forward masih phantom"
    assert "semua D (forward)" in out


def test_dashboard_pnl_usd_terkoreksi(tmp_path, monkeypatch):
    """[FIX 13/10] Fixture deterministik.

    Versi lama membaca JURNAL LIVE lalu menuntut baris phantom 0x385f4f
    (ts=1791525401) ada di daftar closed. Baris itu DIHAPUS dari jurnal live
    12/10 (cleanup junk row) + 7 baris artefak QUOTE-pool dinetralkan (usd->0)
    -> tes lama gagal bukan karena regresi kode, tapi karena data live berubah.
    Sekarang: jurnal + sidecar sementara -> tetap menguji jalur kode usd_real
    (phantom tidak boleh dihitung sebagai profit) tanpa bergantung data live.
    """
    dash = _load("regime_dashboard_t", TOOLS / "regime_dashboard.py")
    tok = "0x385f4f8ae47651ce5f58f5265395a669f8281e18"
    j = tmp_path / "regime_journal.csv"
    j.write_text(
        "ts,event_kind,token,symbol,regime,price,usd,outcome_pct,msg\n"
        f"{PHANTOM_TS - 3600},BUY,{tok},0x385f4f,D_MIGRATED,1.0,1000.0,,entry\n"
        f"{PHANTOM_TS},SELL,{tok},0x385f4f,D_MIGRATED,236.0,{PHANTOM_USD},10.0,phantom\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(dash, "JOURNAL", j)
    monkeypatch.setattr(dash, "_CORR", {(PHANTOM_TS, tok[:16].lower()): 0.0})
    _op, closed = dash.collect()
    ph = [c for c in closed if c["ts_exit"] == PHANTOM_TS]
    assert ph, "baris phantom harus ada di daftar closed"
    assert ph[0]["pnl_usd"] == 0.0
    assert ph[0]["pnl_written"] == pytest.approx(PHANTOM_USD, abs=0.01)


def test_k16_lewati_baris_terkoreksi():
    p = subprocess.run([PY, "-X", "utf8", str(TOOLS / "k16_sl_recovery.py"),
                        "--days", "30", "--limit", "50"],
                       capture_output=True, text=True, timeout=300, cwd=str(ROOT))
    out = (p.stdout or "") + (p.stderr or "")
    assert p.returncode == 0, out
    # 4 baris unit-mismatch pra-guard (usd_real 0) tak boleh lagi dihitung sebagai SL
    assert "-100.00%" not in out and "-100,00%" not in out, "baris artefak masih jadi SL event"
