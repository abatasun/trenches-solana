# -*- coding: utf-8 -*-
"""K174b (15/11) — uji backfill klasifikasi tombstone (cache-only, 0 jaringan).

Sumber kebenaran: laporan manual 15/11 (196 tombstone → 188 fetch-gagal +
8 pre-migration). Script tools/_k174b_backfill_tombstones.py harus reproduksi
klasifikasi yang sama dgn aturan is_pre_migration() K174.
"""
import json
import os
import sys

import pytest

BOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT)

tools_dir = os.path.join(BOT, "tools")
if tools_dir not in sys.path:
    sys.path.insert(0, tools_dir)

import _k174b_backfill_tombstones as bf  # noqa: E402


# ---------- classify_from_info: paritas dgn is_pre_migration() K174 ----------

def test_k174b_premig_launchpad_belum_migrasi():
    info = {"launchpad_platform": "pons_v2", "migrated_pool": ""}
    assert bf.classify_from_info(info) == bf.REASON_PREMIG


def test_k174b_premig_field_alternatif():
    info = {"launchpad": "clanker", "migrated_pool": ""}
    assert bf.classify_from_info(info) == bf.REASON_PREMIG


def test_k174b_sudah_migrasi_bukan_premig():
    info = {"launchpad_platform": "pons_v2",
            "migrated_pool": "0x3c49c1b3555e35cad29fdb76339612670b16d20a"}
    assert bf.classify_from_info(info) == bf.REASON_FAIL


def test_k174b_bukan_launchpad():
    info = {"launchpad_platform": "", "migrated_pool": ""}
    assert bf.classify_from_info(info) == bf.REASON_FAIL


def test_k174b_fail_open_tanpa_info():
    """Tanpa info cache -> alasan lama (fail-open, konsisten engine)."""
    assert bf.classify_from_info(None) == bf.REASON_FAIL
    assert bf.classify_from_info({}) == bf.REASON_FAIL


# ---------- main(): end-to-end dgn file fixture tmp_path ----------

@pytest.fixture()
def env(tmp_path):
    """Struktur logs/ + data/ mini di tmp_path, monkeypatch path modul."""
    logs = tmp_path / "logs"
    data = tmp_path / "data"
    logs.mkdir()
    data.mkdir()

    tomb = {
        "0xAAAA" + "aa" * 18: {"ts": 1794000000.0, "symbol": "PRE"},
        "0xBBBB" + "bb" * 18: {"ts": 1794000001.0, "symbol": "MIG"},
        "0xCCCC" + "cc" * 18: {"ts": 1794000002.0, "symbol": "NOLP"},
        "0xDDDD" + "dd" * 18: {"ts": 1794000003.0, "symbol": "GONE"},  # tanpa cache
    }
    cache = {
        "info|robinhood:" + "0xaaaa" + "aa" * 18: {
            "ts": 1794000100.0,
            "data": {"launchpad_platform": "pons_v2", "migrated_pool": ""},
        },
        "info|robinhood:" + "0xbbbb" + "bb" * 18: {
            "ts": 1794000100.0,
            "data": {"launchpad_platform": "pons_v2",
                     "migrated_pool": "0x3c49" + "00" * 28},
        },
        "info|robinhood:" + "0xcccc" + "cc" * 18: {
            "ts": 1794000100.0,
            "data": {"launchpad_platform": "", "migrated_pool": ""},
        },
    }
    (logs / "regime_prune_tombstones.json").write_text(json.dumps(tomb), "utf-8")
    (data / "gmgn_cache_info.json").write_text(json.dumps(cache), "utf-8")

    bf.BOT = str(tmp_path)
    bf.TOMBSTONES = str(logs / "regime_prune_tombstones.json")
    bf.CACHE_INFO = str(data / "gmgn_cache_info.json")
    bf.OUT = str(logs / "regime_tombstones_classified.json")
    return {"out": bf.OUT, "logs": logs}


def test_k174b_main_klasifikasi_end_to_end(env, capsys):
    bf.main()
    out = json.load(open(env["out"], encoding="utf-8"))
    assert len(out) == 4
    assert out["0xAAAA" + "aa" * 18]["reason"] == bf.REASON_PREMIG
    assert out["0xBBBB" + "bb" * 18]["reason"] == bf.REASON_FAIL  # sudah migrasi
    assert out["0xCCCC" + "cc" * 18]["reason"] == bf.REASON_FAIL  # bukan launchpad
    # fail-open: tanpa cache -> alasan lama
    assert out["0xDDDD" + "dd" * 18]["reason"] == bf.REASON_FAIL
    for ent in out.values():
        assert ent["reason_src"] == "backfill"
    txt = capsys.readouterr().out
    assert "pre-mig   : 1 (25%)" in txt


def test_k174b_main_idempotent_dan_kecilkan_premig(env):
    bf.main()
    bf.main()  # jalankan ulang — hasil sama, tidak dobel/ubah
    out = json.load(open(env["out"], encoding="utf-8"))
    assert sum(1 for e in out.values() if e["reason"] == bf.REASON_PREMIG) == 1


def test_k174b_main_pertahankan_reason_asli_k174(env):
    """Entri reason_src != backfill (hasil live K174) tidak ditimpa."""
    live_addr = "0xEEEE" + "ee" * 18
    tomb = json.load(open(bf.TOMBSTONES, encoding="utf-8"))
    tomb[live_addr] = {"ts": 1794000004.0, "symbol": "LIVE"}
    json.dump(tomb, open(bf.TOMBSTONES, "w", encoding="utf-8"))

    bf.OUT = str(env["logs"] / "regime_tombstones_classified.json")
    with open(bf.OUT, "w", encoding="utf-8") as fh:
        json.dump({live_addr: {"ts": 1794000004.0, "symbol": "LIVE",
                               "reason": bf.REASON_PREMIG,
                               "reason_src": "k174-live"}}, fh)
    bf.main()
    out = json.load(open(bf.OUT, encoding="utf-8"))
    assert out[live_addr]["reason_src"] == "k174-live"
    assert out[live_addr]["reason"] == bf.REASON_PREMIG
