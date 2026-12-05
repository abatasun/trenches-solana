"""Test wallet-layer adapters (Birdeye + pool token address) — semua dimock.

Verifikasi bahwa pipeline wallet layer akan bekerja begitu BIRDEYE_API_KEY
diisi, tanpa perlu key asli / panggilan HTTP nyata.
"""
from __future__ import annotations

import pytest

from trenches.config import TrenchesConfig
from trenches import data as data_mod


def test_gecko_pool_token_address_strips_prefix(monkeypatch):
    """gecko_pool_token_address mengambil base-token dari relationships + strip 'solana_'."""
    payload = {
        "data": {
            "relationships": {
                "base_token": {"data": {"id": "solana_ABC123"}}
            }
        }
    }
    monkeypatch.setattr(data_mod, "_http_json", lambda *a, **k: payload)
    cfg = TrenchesConfig()
    assert data_mod.gecko_pool_token_address(cfg, "poolX") == "ABC123"


def test_gecko_pool_token_address_missing_returns_none(monkeypatch):
    monkeypatch.setattr(data_mod, "_http_json", lambda *a, **k: {"data": {}})
    cfg = TrenchesConfig()
    assert data_mod.gecko_pool_token_address(cfg, "poolX") is None


def test_birdeye_requires_key(monkeypatch):
    """Tanpa BIRDEYE_API_KEY -> DataSourceError (bukan crash, gate dilewati di machine)."""
    monkeypatch.delenv("BIRDEYE_API_KEY", raising=False)
    cfg = TrenchesConfig()
    with pytest.raises(data_mod.DataSourceError):
        data_mod.birdeye_token_overview(cfg, "TOKEN")


def test_birdeye_overview_parses_holders(monkeypatch):
    """Dengan key -> holders & top10_concentration diparse dari respons."""
    monkeypatch.setenv("BIRDEYE_API_KEY", "fake-key")
    payload = {
        "data": {
            "price": 0.01,
            "volume24h": 50000,
            "liquidity": 120000,
            "holder": 340,
            "top10HolderPercent": 32.5,
        }
    }
    monkeypatch.setattr(data_mod, "_http_json", lambda *a, **k: payload)
    cfg = TrenchesConfig()
    snap = data_mod.birdeye_token_overview(cfg, "TOKEN")
    assert snap.holders == 340
    assert snap.top10_concentration == 32.5
    assert snap.liquidity_usd == 120000


def test_birdeye_holders_structure(monkeypatch):
    """birdeye_token_holders -> list dict amount/amount_usd (tanpa percent)."""
    monkeypatch.setenv("BIRDEYE_API_KEY", "fake-key")
    payload = {"data": {"items": [
        {"owner": "A", "amount": 100, "amount_usd": 1000},
        {"owner": "B", "amount": 50, "amount_usd": 500},
    ]}}
    monkeypatch.setattr(data_mod, "_http_json", lambda *a, **k: payload)
    cfg = TrenchesConfig()
    holders = data_mod.birdeye_token_holders(cfg, "TOKEN", limit=2)
    assert len(holders) == 2
    assert holders[0]["address"] == "A"
    assert holders[0]["amount"] == 100


def test_birdeye_top10_concentration(monkeypatch):
    """birdeye_top10_concentration -> float dari top10_hold_percent."""
    monkeypatch.setenv("BIRDEYE_API_KEY", "fake-key")
    payload = {"data": {"top10_hold_percent": 19.86}}
    monkeypatch.setattr(data_mod, "_http_json", lambda *a, **k: payload)
    cfg = TrenchesConfig()
    assert data_mod.birdeye_top10_concentration(cfg, "TOKEN") == 19.86


def test_birdeye_top10_none_without_key(monkeypatch):
    """Tanpa key -> None (gate dilewati)."""
    monkeypatch.delenv("BIRDEYE_API_KEY", raising=False)
    cfg = TrenchesConfig()
    assert data_mod.birdeye_top10_concentration(cfg, "TOKEN") is None


def test_env_loaded_from_dotenv(monkeypatch):
    """data.py load_dotenv tidak crash kalau .env ada atau tidak."""
    # Tidak crash, apapun state-nya
    assert callable(data_mod._birdeye_key)
