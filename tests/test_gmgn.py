"""Test GMGN adapter (gmgn.py) — semua subprocess di-mock, tanpa CLI/key asli."""
from __future__ import annotations

import json
import pytest

from trenches import gmgn as gmgn_mod


def test_gmgn_requires_key(monkeypatch):
    """Tanpa GMGN_API_KEY DAN tanpa config file -> _gmgn_available False (gate lewati)."""
    monkeypatch.delenv("GMGN_API_KEY", raising=False)
    # mock path config file gmgn-cli jadi tidak ada
    monkeypatch.setattr(gmgn_mod.Path, "home", lambda: gmgn_mod.Path("/nonexistent_home"))
    assert gmgn_mod._gmgn_available() is False
    s = gmgn_mod.gmgn_security("TOKEN")
    assert s.rug_ratio is None
    assert s.is_honeypot is None


def test_gmgn_available_false_when_cli_missing(monkeypatch):
    """Key ada tapi gmgn-cli tidak terinstall -> False (tidak crash)."""
    monkeypatch.setenv("GMGN_API_KEY", "key")
    import subprocess

    def fake_run(*a, **k):
        raise FileNotFoundError("gmgn-cli not found")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert gmgn_mod._gmgn_available() is False


def test_gmgn_security_parses_hardstops(monkeypatch):
    """Parsing respons: honeypot, rug_ratio, sell_tax, renounced."""
    monkeypatch.setenv("GMGN_API_KEY", "key")
    import subprocess

    payload = {"data": {
        "is_honeypot": "yes",
        "rug_ratio": 0.45,
        "sell_tax": 0.12,
        "top_10_holder_rate": 0.7,
        "renounced_mint": 0,
        "renounced_freeze_account": 0,
        "smart_degen_count": 2,
        "bundler_rate": 0.4,
        "rat_trader_amount_rate": 0.3,
        "is_wash_trading": False,
    }}
    class _R:
        returncode = 0
        stdout = json.dumps(payload)

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _R())
    monkeypatch.setattr(gmgn_mod, "_gmgn_available", lambda: True)
    s = gmgn_mod.gmgn_security("TOKEN")
    assert s.is_honeypot is True
    assert s.rug_ratio == 0.45
    assert s.sell_tax == 0.12
    assert s.top10_holder_rate == 0.7
    assert s.renounced_mint is False
    assert s.renounced_freeze is False
    assert s.smart_degen_count == 2
    assert s.bundler_rate == 0.4


def test_gmgn_clean_security(monkeypatch):
    """Security bersih -> field benar, tidak ada hard-stop."""
    monkeypatch.setenv("GMGN_API_KEY", "key")
    import subprocess

    payload = {"data": {
        "is_honeypot": "no",
        "rug_ratio": 0.05,
        "sell_tax": 0.01,
        "top_10_holder_rate": 0.3,
        "renounced_mint": 1,
        "renounced_freeze_account": 1,
        "smart_degen_count": 5,
    }}
    class _R:
        returncode = 0
        stdout = json.dumps(payload)

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _R())
    monkeypatch.setattr(gmgn_mod, "_gmgn_available", lambda: True)
    s = gmgn_mod.gmgn_security("TOKEN")
    assert s.is_honeypot is False
    assert s.rug_ratio == 0.05
    assert s.renounced_mint is True
    assert s.renounced_freeze is True


def test_gmgn_nonzero_exit_returns_empty(monkeypatch):
    """gmgn-cli returncode != 0 -> GmgnSecurity kosong (gate lewati, tidak crash)."""
    monkeypatch.setenv("GMGN_API_KEY", "key")
    import subprocess

    class _R:
        returncode = 1
        stdout = "error"

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _R())
    monkeypatch.setattr(gmgn_mod, "_gmgn_available", lambda: True)
    s = gmgn_mod.gmgn_security("TOKEN")
    assert s.rug_ratio is None
