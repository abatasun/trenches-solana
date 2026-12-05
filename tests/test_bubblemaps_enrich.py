"""Test bubblemaps_enrich — fail-open, parser metrik, field karne, anotasi alert.

Semua network DI-MOCK di level import/fungsi (aturan repo: mock at import level).
Jalankan: .venv eth-usdc-base-bot → python -m pytest tests/test_bubblemaps_enrich.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))

import bubblemaps_enrich as bm  # noqa: E402


# ---------- fixtures ----------
HOLDERS = [
    {"address": f"0x{i:040x}",
     "address_details": {"is_contract": i % 5 == 0, "is_cex": i == 1,
                         "is_supernode": i < 2, "degree": 10 * i},
     "holder_data": {"share": share, "rank": i + 1, "amount": share * 1_000}}
    for i, share in enumerate([0.30, 0.20, 0.10, 0.05, 0.05,
                               0.04, 0.04, 0.04, 0.03, 0.03][:10])
]
EDGES = [{"from_address": HOLDERS[0]["address"],
          "to_address": HOLDERS[1]["address"], "rel_type": "GROUPED_TRANSFER"},
         {"from_address": HOLDERS[0]["address"],
          "to_address": HOLDERS[2]["address"], "rel_type": "GROUPED_TRANSFER"}]


@pytest.fixture(autouse=True)
def _no_net(monkeypatch):
    """Matikan seluruh network di level fungsi; set response per-test."""
    monkeypatch.setattr(bm, "_anon_idtoken", lambda: "tok" if bm.FBKEY else None)
    monkeypatch.setattr(bm, "_CACHE", {})


# ---------- _xvalidation ----------
def test_xvalidation_shape():
    tok = bm._xvalidation("addresses/token-top-holders")
    parts = tok.split(".")
    assert len(parts) == 3
    import base64, json
    pad = lambda s: s + "=" * (-len(s) % 4)
    pl = json.loads(base64.urlsafe_b64decode(pad(parts[1])))
    assert pl["data"] == "addresses/token-top-holders"
    assert pl["exp"] > 0


def test_xvalidation_no_query_string():
    tok = bm._xvalidation("relationships/subgraph")
    assert "whitelist" not in tok  # query tidak masuk payload


# ---------- fail-open ----------
def test_failopen_bad_ca():
    assert bm.fetch_bubblemaps("robinhood", "not-an-address") is None


def test_failopen_no_idtoken(monkeypatch):
    monkeypatch.setattr(bm, "_anon_idtoken", lambda: None)
    assert bm.fetch_bubblemaps("robinhood", "0x" + "a" * 40) is None


def test_failopen_holders_401(monkeypatch):
    monkeypatch.setattr(bm, "_post",
                        lambda *a, **k: (None, "http 401"))
    assert bm.fetch_bubblemaps("robinhood", "0x" + "a" * 40) is None


def test_failopen_holders_wrong_shape(monkeypatch):
    monkeypatch.setattr(bm, "_post",
                        lambda *a, **k: ({"detail": "x"}, None))
    assert bm.fetch_bubblemaps("robinhood", "0x" + "a" * 40) is None


# ---------- parser metrik ----------
def test_metrics_full(monkeypatch):
    calls = {}

    def fake_post(path, query, body, idt):
        calls[path] = body
        if path == "addresses/token-top-holders":
            return HOLDERS, None
        return EDGES, None

    monkeypatch.setattr(bm, "_post", fake_post)
    ca = "0x" + "b" * 40
    out = bm.fetch_bubblemaps("robinhood", ca.upper())  # harus lowercase sendiri
    assert out is not None
    assert calls["addresses/token-top-holders"] == {"chain": "robinhood",
                                                    "address": ca}
    assert calls["relationships/subgraph"] == [h["address"] for h in HOLDERS]
    assert out["n_holders"] == 10
    assert out["top1_pct"] == 30.0
    assert out["top5_pct"] == 70.0
    assert out["top10_pct"] == 88.0
    assert out["n_contract"] == 2      # i=0, i=5
    assert out["n_cex"] == 1
    assert out["n_supernode"] == 2
    assert out["n_edges"] == 2
    assert out["cluster_wallets"] == 3  # 0,1,2
    # share 0..2 = 0.30+0.20+0.10 = 60%
    assert out["cluster_supply_pct"] == 60.0


def test_cache_hit(monkeypatch):
    n = {"c": 0}

    def fake_post(path, query, body, idt):
        n["c"] += 1
        if path == "addresses/token-top-holders":
            return HOLDERS, None
        return [], None

    monkeypatch.setattr(bm, "_post", fake_post)
    ca = "0x" + "c" * 40
    bm.fetch_bubblemaps("robinhood", ca)
    bm.fetch_bubblemaps("robinhood", ca)
    assert n["c"] == 2  # 1 holders + 1 subgraph, cached call tidak nambah


def test_cache_force(monkeypatch):
    monkeypatch.setattr(bm, "_post",
                        lambda *a, **k: (HOLDERS, None)
                        if a[0] == "addresses/token-top-holders" else ([], None))
    ca = "0x" + "d" * 40
    bm.fetch_bubblemaps("robinhood", ca)
    bm.fetch_bubblemaps("robinhood", ca, force=True)
    # force mengabaikan cache — tidak error, cukup.


# ---------- karne field ----------
def test_karne_field_none_on_nodata():
    assert bm.karne_distribution_field(None) is None
    assert bm.karne_distribution_field({}) is None


def test_karne_field_concentrated():
    assert bm.karne_distribution_field({"top10_pct": 60.0}) == 0
    assert bm.karne_distribution_field({"cluster_supply_pct": 79.6}) == 0
    assert bm.karne_distribution_field({"top10_pct": 94.9,
                                        "cluster_supply_pct": 79.6}) == 0


def test_karne_field_clean():
    assert bm.karne_distribution_field({"top10_pct": 20.0,
                                        "cluster_supply_pct": 15.0}) == 1
    assert bm.karne_distribution_field({"top10_pct": 49.9,
                                        "cluster_supply_pct": 0.0}) == 1


# ---------- alert note ----------
def test_alert_note_empty_on_none():
    assert bm.alert_note(None) == ""


def test_alert_note_format():
    s = bm.alert_note({"top10_pct": 94.9, "cluster_wallets": 12,
                       "cluster_supply_pct": 79.6})
    assert "BM top10 94.9%" in s
    assert "kluster 12w 79.6%" in s
