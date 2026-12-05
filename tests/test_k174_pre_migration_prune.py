# -*- coding: utf-8 -*-
"""K174 (14/11) — klasifikasi prune launchpad pre-migration.

Kasus akar: 0x04fabf (OSSYRA, pons_v2, launchpad_progress 18%) di-prune K46c
dengan alasan "3x fetch gagal" padahal penyebab struktural: belum migrasi ke
DEX → tak ada pool → tak ada jalur bar (gecko/gmgn/on-chain K173).
"""
from trenches import gmgn_enrich


# ---------- is_pre_migration: murni dari dict info (cache layer di-mock) ----------

def _mock_info(monkeypatch, info):
    monkeypatch.setattr(gmgn_enrich, "_cache_get", lambda *a, **k: info)
    monkeypatch.setattr(gmgn_enrich, "_cache_put", lambda *a, **k: None)


def test_k174_launchpad_belum_migrasi(monkeypatch):
    """OSSYRA-case: launchpad ada, migrated_pool kosong → True (prune sah)."""
    _mock_info(monkeypatch, {
        "launchpad_platform": "pons_v2", "launchpad_status": 0,
        "launchpad_progress": 0.18, "migrated_pool": "",
    })
    assert gmgn_enrich.is_pre_migration("0x04fabf" + "0" * 34) is True


def test_k174_launchpad_sudah_migrasi(monkeypatch):
    """Sudah migrasi → pool DEX ada → False (bar harus tersedia)."""
    _mock_info(monkeypatch, {
        "launchpad_platform": "pons_v2", "launchpad_status": 1,
        "migrated_pool": "0x3c49c1b3555e35cad29fdb76339612670b16d20a",
    })
    assert gmgn_enrich.is_pre_migration("0x14a64d" + "0" * 34) is False


def test_k174_bukan_launchpad(monkeypatch):
    """Token normal (bukan launchpad) → False."""
    _mock_info(monkeypatch, {"launchpad_platform": "", "migrated_pool": ""})
    assert gmgn_enrich.is_pre_migration("0xaaaaaa" + "0" * 34) is False


def test_k174_info_tak_tersedia_fail_open(monkeypatch):
    """Info None (cache kosong + CLI gagal) → None → pemanggil pakai alasan lama."""
    monkeypatch.setattr(gmgn_enrich, "_cache_get", lambda *a, **k: None)
    monkeypatch.setattr(gmgn_enrich, "_run", lambda *a, **k: None)
    assert gmgn_enrich.is_pre_migration("0xbbbbbb" + "0" * 34) is None


def test_k174_launchpad_field_alternatif(monkeypatch):
    """Info dgn field 'launchpad' saja (tanpa launchpad_platform) tetap terdeteksi."""
    _mock_info(monkeypatch, {"launchpad": "pons_v2", "migrated_pool": ""})
    assert gmgn_enrich.is_pre_migration("0xcccccc" + "0" * 34) is True


# ---------- wiring engine: format alasan konsisten (unit ringan, tanpa jalankan loop) ----------

def test_k174_engine_wiring_statis():
    """Blok K46c di engine.py memakai is_pre_migration + _prune_reason."""
    import inspect
    from regime import engine
    src = inspect.getsource(engine)
    assert "is_pre_migration" in src
    assert "_prune_reason" in src
    assert "launchpad belum migrasi (bonding " in src
    assert '[K174]' in src


def test_k174_live_ossyra():
    """Live check: OSSYRA (sudah di-cache GMGN dari cycle engine) → True."""
    tok = "0x04fabf48975b3e3a6563f582e5cd6ffd61992fff"
    v = gmgn_enrich.is_pre_migration(tok)
    # cache live masih ada (TTL 6j) → harus True; bila cache basi & CLI gagal,
    # fail-open None — jangan biarkan False (itu berarti salah baca field).
    assert v in (True, None)
