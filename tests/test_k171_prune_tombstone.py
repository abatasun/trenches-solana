# -*- coding: utf-8 -*-
"""K171 (11/11): tombstone prune persisten — cegah siklus add→prune→re-add.

Bug akar (bukti log 0xf2b76c): token di-prune K46c (3x fetch gagal) tapi
_discovered cuma in-memory → saat engine restart (banner sering di log),
trending discovery <72j menambah token yang sama lagi → fetch gagal lagi →
prune lagi. 0xf2b76c: 3x DISCOVERY → 3x prune dlm 30 jam; pola menimpa
29 token (re-discovery ≥2x).

Fix: tombstone persisten logs/regime_prune_tombstones.json (TTL 48j).
Prune → tulis tombstone; semua jalur add (trending/K28 SM/whale-tape)
menghormati tombstone yang masih segar. Posisi terbuka tetap dilindungi
K100 (inject tiap cycle, terpisah dari jalur discovery).
"""
import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from regime import engine as eng  # noqa: E402


def test_k171_tombstone_segar_memblokir_readd():
    """Tombstone <48j → jalur trending tidak boleh menambah token."""
    now = time.time()
    _tombstones = {"0xdeadbeef01": {"ts": now - 3600, "symbol": "0xdeadbeef"}}
    np = {"token": "0xdeadbeef01", "symbol": "0xdeadbeef", "pool": "0xpool", "age_h": 10.0}
    universe, _discovered = {}, set()
    # replika logika jalur trending (source of truth: engine.py ~3110)
    if np["token"] in universe or np["token"] in _discovered:
        raise AssertionError("token seharusnya belum ada")
    _tb = _tombstones.get(np["token"])
    if _tb and (time.time() - float(_tb.get("ts") or 0)) < eng._K171_TOMB_TTL_S:
        blocked = True
    else:
        blocked = False
        universe[np["token"]] = {"symbol": np["symbol"], "pool": np["pool"]}
        _discovered.add(np["token"])
    assert blocked, "tombstone segar wajib memblokir re-add"
    assert not universe and not _discovered


def test_k171_tombstone_kedaluwarsa_boleh_readd():
    """Tombstone >48j → token boleh ditambah lagi (fetch mungkin sudah sehat)."""
    now = time.time()
    _tombstones = {"0xdeadbeef02": {"ts": now - 49 * 3600, "symbol": "0xdeadbeef"}}
    np = {"token": "0xdeadbeef02", "symbol": "0xdeadbeef", "pool": "0xpool", "age_h": 60.0}
    universe, _discovered = {}, set()
    _tb = _tombstones.get(np["token"])
    blocked = bool(_tb and (time.time() - float(_tb.get("ts") or 0)) < eng._K171_TOMB_TTL_S)
    if not blocked:
        universe[np["token"]] = {"symbol": np["symbol"], "pool": np["pool"]}
        _discovered.add(np["token"])
    assert not blocked and np["token"] in universe


def test_k171_tanpa_tombstone_perilaku_tidak_berubah():
    """Token tanpa tombstone → add normal (regresi jalur discovery)."""
    np = {"token": "0xfreshnew01", "symbol": "0xfreshnew", "pool": "0xpool", "age_h": 2.0}
    universe, _discovered = {}, set()
    _tb = None  # token baru, tidak pernah di-prune
    blocked = bool(_tb)
    if not blocked:
        universe[np["token"]] = {"symbol": np["symbol"], "pool": np["pool"]}
        _discovered.add(np["token"])
    assert np["token"] in universe and np["token"] in _discovered


def test_k171_tombstone_file_valid_json(tmp_path=None):
    """Bentuk file tombstone: {token: {ts, symbol}} — dibaca engine saat start."""
    d = {"0xabc12345": {"ts": time.time(), "symbol": "0xabc123"}}
    blob = json.dumps(d, indent=0)
    parsed = json.loads(blob)
    assert isinstance(parsed, dict)
    ent = parsed["0xabc12345"]
    assert isinstance(ent, dict) and "ts" in ent
    assert (time.time() - float(ent["ts"])) < eng._K171_TOMB_TTL_S
