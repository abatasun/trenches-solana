# -*- coding: utf-8 -*-
"""K10 tahap-1 test — discovery multi-page trending (page 1-3).

Perluasan coverage discovery TANPA mengubah filter (umur <72j) & max_new.
Strategi fungsinya di-mock — yang diuji: multi-page loop, dedup antar page,
max_new cap, toleransi page gagal (429/404), filter umur.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from unittest.mock import patch

from regime import engine
from regime.config import RegimeConfig

CFG = RegimeConfig()


def _pool(pid, age_h, name="TEST"):
    """Mock pool object Gecko-style."""
    from datetime import datetime, timezone
    created = datetime.fromtimestamp(
        __import__("time").time() - age_h * 3600, tz=timezone.utc
    ).isoformat().replace("+00:00", "Z")
    return {
        "id": pid,
        "attributes": {"pool_created_at": created, "name": f"{name} / WETH"},
        "relationships": {"base_token": {"data": {"id": f"robinhood_{pid}"}}},
    }


def _mock_gecko(pages):
    """pages: dict page->list of pools; page yang tidak ada = raise (simulasi 404)."""
    def fake(url):
        page = int(url.split("page=")[1])
        if page not in pages:
            raise RuntimeError("404")
        return {"data": pages[page]}
    return fake


def test_multi_page_scan():
    pages = {1: [_pool("p1", 10)], 2: [_pool("p2", 20)], 3: [_pool("p3", 30)]}
    with patch.object(engine, "_gecko_json", _mock_gecko(pages)):
        out = engine.discover_new_pools(CFG, max_new=8)
    assert {o["token"] for o in out} == {"p1", "p2", "p3"}, out


def test_dedup_across_pages():
    dup = _pool("p1", 10)
    pages = {1: [dup], 2: [dup], 3: [dup]}
    with patch.object(engine, "_gecko_json", _mock_gecko(pages)):
        out = engine.discover_new_pools(CFG, max_new=8)
    assert len(out) == 1, out


def test_max_new_cap():
    pages = {1: [_pool(f"p{i}", 10 + i) for i in range(6)],
             2: [_pool(f"q{i}", 10 + i) for i in range(6)]}
    with patch.object(engine, "_gecko_json", _mock_gecko(pages)):
        out = engine.discover_new_pools(CFG, max_new=8)
    assert len(out) == 8, out  # 6 dari page1 + 2 dari page2


def test_page_failure_tolerated():
    # page 2 & 3 gagal (404/429) — page 1 tetap menghasilkan
    pages = {1: [_pool("p1", 10), _pool("p2", 20)]}
    with patch.object(engine, "_gecko_json", _mock_gecko(pages)):
        out = engine.discover_new_pools(CFG, max_new=8)
    assert len(out) == 2, out


def test_age_filter_still_applies():
    # pool tua (>72j) di page 2 tetap ditolak
    pages = {1: [], 2: [_pool("old", 100)]}
    with patch.object(engine, "_gecko_json", _mock_gecko(pages)):
        out = engine.discover_new_pools(CFG, max_new=8)
    assert out == [], out


def test_all_pages_fail():
    with patch.object(engine, "_gecko_json", _mock_gecko({})):
        out = engine.discover_new_pools(CFG, max_new=8)
    assert out == [], out
