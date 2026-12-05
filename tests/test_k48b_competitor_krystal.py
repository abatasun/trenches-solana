# -*- coding: utf-8 -*-
"""K48b test — scan_competitor_pools enrichment Krystal + _resolve_migrate_target.

Cover:
- enrichment kandidat dexscreener dgn fee24h REAL Krystal (bukan vol×tier)
- kandidat Krystal-only masuk list (dexscreener 0 pairs tapi Krystal terindex)
- est_active di-recompute dari Krystal bila pool aktif ter-cover
- fail-open: Krystal None/raise → hasil dexscreener tetap dipakai
- _resolve_migrate_target: fast-path pool_address langsung + legacy fallback
Patch urlopen GLOBAL (di-import lokal dalam fungsi) dgn router per-URL.
"""
import os
import sys
import urllib.request

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from lp_yield import krystal_api
from lp_yield.config import LPConfig
from lp_yield.runner import scan_competitor_pools, _resolve_migrate_target

NET = "0xca9c78dd337a67f6e0077f65f5e9218719d30edf"
ACTIVE_POOL = "0x04263541986025755033c507d2c02863354abe64236878f3455b7d72ad9cce27"
COMP_A = "0x" + "a" * 40   # kompetitor di kedua sumber
COMP_B = "0x" + "b" * 40   # kompetitor Krystal-only


def _dexscreener_payload():
    """Kompetitor A: vol×tier est tinggi (biar masuk kandidat)."""
    return {"pairs": [{
        "chainId": "robinhood", "pairAddress": COMP_A,
        "baseToken": {"symbol": "USDG"}, "quoteToken": {"symbol": "NET"},
        "liquidity": {"usd": "200000"}, "volume": {"h24": "3000000"},
        "feeTier": 3000,
    }]}


def _krystal_payload():
    """A ter-cover (fee real UNGGUL), B Krystal-only UNGGUL, aktif ter-cover."""
    def _pool(addr, t0, t1, tvl, fee24, apr):
        tok = lambda s, a: {"token": {"symbol": s, "address": a}}
        other = "0x" + "9" * 40
        t0a = NET if t0 == "NET" else other
        t1a = NET if t1 == "NET" else other
        return {"poolAddress": addr, "feeTier": 10000, "tvl": str(tvl),
                "token0": tok(t0, t0a), "token1": tok(t1, t1a),
                "stats24h": {"volume": "100000", "fee": str(fee24), "apr": apr},
                "stats1h": {"apr": apr / 2}, "stats7d": {"apr": apr}, "stats30d": {"apr": apr}}
    return [
        _pool(COMP_A, "USDG", "NET", 200000, 100000.0, 1800.0),   # fee real $100K → est 3000
        _pool(COMP_B, "USDG", "NET", 150000, 40000.0, 950.0),     # krystal-only → est 1600
        _pool(ACTIVE_POOL, "USDG", "NET", 234252, 11803.0, 1839.0),  # aktif → est 302.35
    ]


@pytest.fixture()
def router(monkeypatch):
    """Route urlopen: dexscreener → payload A; krystal → payload K."""
    calls = {"urls": []}

    def fake_urlopen(req, timeout=None):
        url = req.full_url
        calls["urls"].append(url)
        if "dexscreener" in url:
            import json
            return _FakeResp(json.dumps(_dexscreener_payload()).encode())
        if "krystal" in url:
            import json
            return _FakeResp(json.dumps(_krystal_payload()).encode())
        raise AssertionError(f"url tak terduga: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(krystal_api.urllib.request, "urlopen", fake_urlopen)
    return calls


class _FakeResp:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self):
        return self._payload


def _cfg():
    return LPConfig(pool_address=ACTIVE_POOL, pool_label="USDG/NET 1.6%", fee_tier=0.016)


def _snap():
    return {"ts": 1.0, "price_net_usd": 0.0015, "volume_24h": 786840.0, "liquidity_usd": 234252.0}


def test_krystal_enriches_candidate(router, monkeypatch):
    """Kandidat dexscreener match Krystal → fee24h_real + est dari fee REAL."""
    monkeypatch.setenv("KRYSTAL_API_KEY", "k")
    out = scan_competitor_pools(_cfg(), _snap())
    assert out is not None and out, "harus ada kandidat"
    cand = next(c for c in out if COMP_A in (c.get("pool_address") or ""))
    assert cand["fee24h_real"] == pytest.approx(100000.0)
    # est share = fee24h_real × (capital/tvl) = 100000 × (6000/200000) = 3000
    assert cand["est_share_usd_day"] == pytest.approx(3000.0)


def test_krystal_only_candidate_added(router, monkeypatch):
    """Pool Krystal-only (tak ada di dexscreener) ikut jadi kandidat."""
    monkeypatch.setenv("KRYSTAL_API_KEY", "k")
    out = scan_competitor_pools(_cfg(), _snap())
    cand_b = next((c for c in out if COMP_B in (c.get("pool_address") or "")), None)
    assert cand_b is not None, f"COMP_B harus masuk: {out}"
    assert cand_b["src"] == "krystal"
    # est B = 40000 × (6000/150000) = 1600 > 302.35×1.25 ✓ lolos re-filter
    assert cand_b["est_share_usd_day"] == pytest.approx(1600.0)


def test_refilter_drops_overestimated(router, monkeypatch):
    """Kandidat dexscreener yang fee REAL-nya tak unggul (est < threshold×1.25)
    dibuang pasca-enrichment — dexscreener vol×tier overestimate menyesatkan."""
    monkeypatch.setenv("KRYSTAL_API_KEY", "k")
    # payload khusus: COMP_A fee real $5K (est 150 < 302×1.25) → harus dibuang
    monkeypatch.setattr(krystal_api, "fetch_pools", lambda *a, **k: _krystal_payload_low_a())
    out = scan_competitor_pools(_cfg(), _snap())
    cand_a = next((c for c in out if COMP_A in (c.get("pool_address") or "")), None)
    assert cand_a is None, f"COMP_A (fee real $5K < threshold) harus dibuang: {out}"


def _krystal_payload_low_a():
    """Varian: COMP_A ter-cover tapi fee REAL-nya kecil (dexscreener overestimate)."""
    def _pool(addr, tvl, fee24, apr):
        tok = lambda s, a: {"token": {"symbol": s, "address": a}}
        other = "0x" + "9" * 40
        return {"poolAddress": addr, "feeTier": 10000, "tvl": str(tvl),
                "token0": tok("USDG", other), "token1": tok("NET", NET),
                "stats24h": {"volume": "100000", "fee": str(fee24), "apr": apr},
                "stats1h": {"apr": apr / 2}, "stats7d": {"apr": apr}, "stats30d": {"apr": apr}}
    return [
        _pool(COMP_A, 200000, 5000.0, 900.0),     # fee real $5K → est 150
        _pool(ACTIVE_POOL, 234252, 11803.0, 1839.0),  # aktif → est 302.35
    ]


def test_est_active_from_krystal(router, monkeypatch):
    """est_active = fee24h_real aktif × capital/tvl (apples-to-apples)."""
    monkeypatch.setenv("KRYSTAL_API_KEY", "k")
    out = scan_competitor_pools(_cfg(), _snap())
    for c in (out or []):
        # est_active krystal = 11803 × (6000/234252) = 302.35
        assert c["active_share_usd_day"] == pytest.approx(302.35, rel=0.01)


def test_failopen_krystal_none(router, monkeypatch):
    """Krystal down (None) → hasil dexscreener tetap ada, tidak crash."""
    monkeypatch.setenv("KRYSTAL_API_KEY", "k")
    monkeypatch.setattr(krystal_api, "fetch_pools", lambda *a, **k: None)
    out = scan_competitor_pools(_cfg(), _snap())
    assert out is not None
    # kandidat dexscreener ada (est 3000000*0.3*(6000/200000)=27000 vs aktif est
    # dexscreener 786840*0.015*(6000/234252)=302.5 → unggul jauh)
    assert any(COMP_A in (c.get("pool_address") or "") for c in out)


def test_resolve_target_fast_path(router, monkeypatch):
    """Kandidat K48b: pool_address+fee_tier langsung — 0 dexscreener call."""
    best = {"pool_address": COMP_B, "fee_tier": 1.0, "liq_usd": 150000}
    n_before = len(router["urls"])
    got = _resolve_migrate_target(best)
    assert got == (COMP_B, 1.0)
    assert len(router["urls"]) == n_before, "tidak boleh ada network call"


def test_resolve_target_legacy_fallback(router):
    """Kandidat legacy (tanpa pool_address) → dexscreener match-by-liq."""
    best = {"liq_usd": 200000.0}
    got = _resolve_migrate_target(best)
    assert got == (COMP_A, 0.3)  # feeTier 3000/1e4
