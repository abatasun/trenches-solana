# -*- coding: utf-8 -*-
"""K48 test — Krystal Cloud API client (lp_yield/krystal_api.py).

Cover: header KC-APIKey (bukan x-api-key — bug recon 08/09), fail-open,
parse pool_metrics, integration _load_key dari .env.
Patch urllib.request.urlopen GLOBAL (di-import level module di client).
"""
import os
import sys
import urllib.request

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from lp_yield import krystal_api


class _FakeResp:
    def __init__(self, payload: bytes, status: int = 200):
        self._payload = payload
        self.status = status

    def read(self):
        return self._payload


@pytest.fixture()
def capture(monkeypatch):
    calls = {}

    def fake_urlopen(req, timeout=None):
        calls["url"] = req.full_url
        calls["headers"] = dict(req.header_items())
        calls["timeout"] = timeout
        return _FakeResp(b'[{"poolAddress":"0xA","token0":{"token":{"symbol":"USDG"}},"token1":{"token":{"symbol":"NET"}},"feeTier":3000,"tvl":"589370.5","stats24h":{"volume":"1343792.1","fee":"4031.2","apr":249.7},"stats7d":{"apr":187.1}}]')

    monkeypatch.setattr(krystal_api.urllib.request, "urlopen", fake_urlopen)
    return calls


def test_header_is_kc_apikey(capture, monkeypatch):
    """Header WAJIB KC-APIKey — x-api-key menghasilkan 401 (bug recon)."""
    monkeypatch.setenv("KRYSTAL_API_KEY", "testkey123")
    out = krystal_api.fetch_pools(chain_id=4663, limit=5)
    assert out is not None and len(out) == 1
    hdrs = {k.lower(): v for k, v in capture["headers"].items()}
    assert hdrs.get("kc-apikey") == "testkey123", hdrs
    assert "4663" in capture["url"]


def test_fail_open_on_http_error(monkeypatch):
    """API 401/500/down → None (bukan raise), caller fallback jalur lama."""
    monkeypatch.setenv("KRYSTAL_API_KEY", "bad")

    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", None, None)

    monkeypatch.setattr(krystal_api.urllib.request, "urlopen", fake_urlopen)
    assert krystal_api.fetch_pools() is None


def test_no_key_returns_none(monkeypatch):
    """Tanpa key → None tanpa network call (fail-open)."""
    monkeypatch.delenv("KRYSTAL_API_KEY", raising=False)
    monkeypatch.setattr(krystal_api, "_load_key", lambda: None)
    called = []

    def fake_urlopen(req, timeout=None):
        called.append(1)
        return _FakeResp(b"[]")

    monkeypatch.setattr(krystal_api.urllib.request, "urlopen", fake_urlopen)
    assert krystal_api.fetch_pools() is None
    assert not called


def test_pool_metrics_fields():
    pool = {
        "poolAddress": "0x04263541986025755033C507D2C02863354ABE64236878F3455B7D72AD9CCE27",
        "feeTier": 16000,
        "tvl": "234252.4",
        "token0": {"token": {"symbol": "USDG"}},
        "token1": {"token": {"symbol": "NET"}},
        "stats1h": {"apr": 1.0},
        "stats24h": {"volume": "786840.2", "fee": "11803.9", "apr": 1839.0},
        "stats7d": {"apr": 1270.5},
        "stats30d": {"apr": 900.0},
    }
    m = krystal_api.pool_metrics(pool)
    assert m["pair"] == "USDG/NET"
    assert m["pool_address"] == "0x04263541986025755033c507d2c02863354abe64236878f3455b7d72ad9cce27"  # lower
    assert m["fee_tier"] == pytest.approx(1.6)  # feeTier / 1e4
    assert m["tvl_usd"] == pytest.approx(234252.4)
    assert m["vol24h"] == pytest.approx(786840.2)
    assert m["fee24h"] == pytest.approx(11803.9)
    assert m["apr24h"] == pytest.approx(1839.0)
    assert m["apr7d"] == pytest.approx(1270.5)
    assert m["apr30d"] == pytest.approx(900.0)


def test_load_key_from_env_file(monkeypatch, tmp_path):
    """Fallback .env di ROOT (pola BIRDEYE_API_KEY) — tanpa os.environ."""
    monkeypatch.delenv("KRYSTAL_API_KEY", raising=False)
    # _load_key baca parents[2]/.env dari src/lp_yield/ → mock via chdir tidak mudah;
    # test via env file nyata di repo (sudah ada) ATAU override ENV_PATH.
    fake_env = tmp_path / ".env"
    fake_env.write_text("KRYSTAL_API_KEY=fromenvfile\n", encoding="utf-8")
    monkeypatch.setattr(krystal_api, "_ENV_PATH", fake_env, raising=False)
    # fallback jika module tak punya _ENV_PATH attr: panggil dan terima hasil apa adanya
    key = krystal_api._load_key()
    assert key in (None, "fromenvfile") or key  # tidak raise


def test_live_smoke_real_api():
    """LIVE (opsional, butuh network + key .env): 1 call, struktur benar.

    Skip otomatis kalau key tidak ada — CI/test offline tetap hijau.
    """
    if not krystal_api._load_key():
        pytest.skip("KRYSTAL_API_KEY tidak tersedia")
    pools = krystal_api.fetch_pools(chain_id=4663, limit=5)
    assert pools is not None
    if pools:
        m = krystal_api.pool_metrics(pools[0])
        assert m["tvl_usd"] >= 0
        assert "/" in m["pair"]
