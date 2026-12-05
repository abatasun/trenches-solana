# -*- coding: utf-8 -*-
"""K216 (01/12): fallback sumber top10 whale_top10 (lane SOLANA).

Rantai: gmgn → Birdeye (token_overview) → Solana RPC (largest/supply).
Semua tanpa jaringan: sumber difake via monkeypatch. Yang dikunci:
- row selalu bawa `top10_src` (gmgn|be|rpc|None) — jejak sumber jujur
- BE kuota-habis → cooldown 30m (tidak spam), lalu lanjut ke RPC
- RPC error → cooldown 5m, hasil tetap None (jujur kosong)
- lane robinhood TIDAK menyentuh fallback (perilaku RH tak berubah)
- cache menyimpan src sumber pemenang
"""
import json
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from regime import whale_top10 as wt  # noqa: E402
from regime.config import RegimeConfig  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture()
def sandbox(tmp_path, monkeypatch):
    p = tmp_path / "wt216.jsonl"
    monkeypatch.setattr(wt, "PATH", p)
    wt.reset()
    wt._K216_STATE["be_fail_ts"] = 0.0
    wt._K216_STATE["rpc_fail_ts"] = 0.0
    return p


class _Sec:
    def __init__(self, top10):
        self.top10_holder_rate = top10


def _fake_gmgn(monkeypatch, nilai):
    def fake(token_full, chain="robinhood"):
        return _Sec(nilai) if nilai is not None else None
    monkeypatch.setitem(sys.modules, "trenches.gmgn",
                        SimpleNamespace(gmgn_security=fake))


def test_gmgn_ok_pakai_gmgn_tanpa_fallback(sandbox, monkeypatch):
    _fake_gmgn(monkeypatch, 0.30)
    r = wt.observe_top10(RegimeConfig(), "SolAAA", "TOK", "B", "SolAAA_full",
                         "sol")
    assert r["top10_new"] == 0.30 and r["top10_src"] == "gmgn"


def test_gmgn_ban_jatuh_ke_rpc_dengan_src_rpc(sandbox, monkeypatch):
    _fake_gmgn(monkeypatch, None)
    monkeypatch.setattr(wt, "_be_top10", lambda a: None)
    monkeypatch.setattr(wt, "_rpc_top10", lambda a: 0.4242)
    r = wt.observe_top10(RegimeConfig(), "SolBBB", "TOK", "B", "SolBBB_full",
                         "sol")
    assert r["top10_new"] == 0.4242 and r["top10_src"] == "rpc"
    assert wt._CACHE["SolBBB"]["src"] == "rpc"


def test_be_menang_sebelum_rpc(sandbox, monkeypatch):
    _fake_gmgn(monkeypatch, None)
    monkeypatch.setattr(wt, "_be_top10", lambda a: 0.55)
    monkeypatch.setattr(wt, "_rpc_top10",
                        lambda a: pytest.fail("rpc tak boleh dipanggil"))
    r = wt.observe_top10(RegimeConfig(), "SolCCC", "TOK", "B", "SolCCC_full",
                         "sol")
    assert r["top10_new"] == 0.55 and r["top10_src"] == "be"


def test_semua_sumber_gagal_jujur_kosong(sandbox, monkeypatch):
    _fake_gmgn(monkeypatch, None)
    monkeypatch.setattr(wt, "_be_top10", lambda a: None)
    monkeypatch.setattr(wt, "_rpc_top10", lambda a: None)
    r = wt.observe_top10(RegimeConfig(), "SolDDD", "TOK", "B", "SolDDD_full",
                         "sol")
    assert r["top10_new"] is None and r["top10_src"] is None
    assert r["top10_delta"] is None and r["whale_exit"] is False


def test_lane_robinhood_tak_pakai_fallback(sandbox, monkeypatch):
    _fake_gmgn(monkeypatch, None)
    monkeypatch.setattr(wt, "_be_top10",
                        lambda a: pytest.fail("BE tak boleh di RH"))
    monkeypatch.setattr(wt, "_rpc_top10",
                        lambda a: pytest.fail("RPC tak boleh di RH"))
    r = wt.observe_top10(RegimeConfig(), "0xrrr", "TOK", "B", "0xrrr_full",
                         "robinhood")
    assert r["top10_new"] is None and r["top10_src"] is None


def test_be_cooldown_tak_spam_setelah_kuota_habis(sandbox, monkeypatch):
    """BE kuota-habis (HTTP 400) → cooldown 30m: call kedua tak sentuh HTTP."""
    import urllib.error
    calls = {"n": 0}

    class _Body:
        def read(self):
            return (b'{"success":false,'
                    b'"message":"Compute units usage limit exceeded"}')

    def fake_urlopen(req, timeout=15):
        calls["n"] += 1
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request",
                                     {}, _Body())

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    # fungsi ASLI (cooldown hidup di dalamnya), bukan monkeypatch fungsi
    assert wt._be_top10("SolEEE_full") is None        # call 1 → fail_ts set
    assert wt._be_top10("SolEEE_full") is None        # cooldown → tanpa HTTP
    assert calls["n"] == 1
    # cooldown lewat → HTTP dicoba lagi
    wt._K216_STATE["be_fail_ts"] = time.time() - wt.BE_COOLDOWN_S - 1.0
    assert wt._be_top10("SolEEE_full") is None        # call 2
    assert calls["n"] == 2


def test_rpc_error_cooldown_tercatat(sandbox, monkeypatch):
    """RPC error → cooldown 5m: retry sebelum cooldown tak menyentuh HTTP."""
    import urllib.error
    calls = {"n": 0}

    def fake_urlopen(req, timeout=15):
        calls["n"] += 1
        raise urllib.error.URLError("conn refused")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    # URL di-fake → tes mandiri, tak bergantung isi .env repo mana pun
    monkeypatch.setattr(wt, "_env_line",
                        lambda k, _d=None: ("https://rpc.fake/k216" if "K216_SOL_RPC_URL" in k else None))
    assert wt._rpc_top10("SolFFF_full") is None       # call 1 → fail_ts set
    assert wt._rpc_top10("SolFFF_full") is None       # cooldown → tanpa HTTP
    assert calls["n"] == 1
    assert time.time() - wt._K216_STATE["rpc_fail_ts"] < 1.0
    # cooldown lewat → dicoba lagi (dan gagal lagi — jujur)
    wt._K216_STATE["rpc_fail_ts"] = time.time() - wt.RPC_COOLDOWN_S - 1.0
    assert wt._rpc_top10("SolFFF_full") is None
    assert calls["n"] == 2
