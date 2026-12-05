"""Smoke test offline trenches_scan (cron script, bukan modul engine).
Mock di level import (gmgn/tg tidak dipanggil), fixture deterministik.
Regresi: SCORE_TOP_K 5->8 (blind-spot UMBRA 05/11: bundler tak ter-enrich).
"""
import importlib.util
import json
import sys
import tempfile
import time
from pathlib import Path

import pytest

SCRIPT = Path.home() / "AppData/Local/hermes/scripts/trenches_scan.py"


def _load():
    # mock di level import: _tg_alert tidak boleh tersentuh
    tg = sys.modules.setdefault("_tg_alert", type(sys)("_tg_alert_stub"))
    if not hasattr(tg, "send"):
        tg.send = lambda txt: None
    spec = importlib.util.spec_from_file_location("trenches_scan", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ts_mod = _load()


def tok(sm=4, rug=0.0, liq=13784, hc=144, kol=0, wash=False):
    return {"symbol": "UMBRA", "market_cap": 14931, "liquidity": liq,
            "holder_count": hc, "smart_degen_count": sm, "renowned_count": kol,
            "volume_24h": 48389, "rug_ratio": rug, "is_wash_trading": wash,
            "created_timestamp": int(time.time()) - 480,
            "address": "Cz2YM1CaVm8FDbET2fZ33hLkhSrUyJJMtCgQxmbhpump",
            "launchpad": "Pump.fun"}


def traders(bundlers=0, susp=0, fresh=0, netpos=0):
    out = []
    for _ in range(bundlers):
        out.append({"maker_token_tags": ["bundler", "top_holder"], "is_suspicious": False,
                    "tags": [], "netflow_usd": 100})
    for _ in range(susp):
        out.append({"maker_token_tags": [], "is_suspicious": True,
                    "tags": [], "netflow_usd": 0})
    for _ in range(fresh):
        out.append({"maker_token_tags": [], "is_suspicious": False,
                    "tags": ["fresh_wallet"], "netflow_usd": 0})
    for _ in range(netpos):
        out.append({"maker_token_tags": [], "is_suspicious": False,
                    "tags": [], "netflow_usd": 80})
    return out or [{"maker_token_tags": ["top_holder"], "is_suspicious": False,
                    "tags": [], "netflow_usd": 0}]


def test_score_top_k_naik_ke_8():
    assert ts_mod.SCORE_TOP_K == 8


def test_parse_chains(monkeypatch):
    # 07/11: SOL dimatikan — default robinhood; env override balikin sol.
    monkeypatch.delenv("SCAN_CHAINS", raising=False)
    assert ts_mod.parse_chains() == ["robinhood"]
    assert ts_mod.parse_chains("") == ["robinhood"]
    assert ts_mod.parse_chains("sol,robinhood") == ["sol", "robinhood"]
    assert ts_mod.parse_chains("SOL, robinhood") == ["sol", "robinhood"]
    assert ts_mod.parse_chains("bogus,") == ["robinhood"]  # typo → fallback default
    monkeypatch.setenv("SCAN_CHAINS", "sol,robinhood")
    assert ts_mod.parse_chains() == ["sol", "robinhood"]


def test_umbra_trench_only_77():
    # fixture 05/11: SM4, rug0, liq13.7k, hc144 -> 50+12+10+5 = 77
    sc, _, _ = ts_mod.score_token(tok(), [])
    assert sc == 77


def test_umbra_dengan_2_bundler_jadi_65():
    # blind-spot fix: kini ter-enrich -> 77 - 2*6 = 65 (INTIP mepet ambang)
    sc, nb, _ = ts_mod.score_token(tok(), traders(bundlers=2))
    assert nb == 2
    assert sc == 65


def test_verdict_ambang():
    assert ts_mod.verdict(64) == "WATCH"
    assert ts_mod.verdict(65) == "INTIP"
    assert ts_mod.verdict(44) == "SKIP"
    assert ts_mod.verdict(45) == "WATCH"
    assert ts_mod.verdict(100) == "INTIP"
    assert ts_mod.verdict(0) == "SKIP"


def test_enrichment_slice_top8():
    # replika pola slicing di main(): 9 token -> 8 teratas (by SM) kena penalti trader
    fresh = [{"_chain": "sol", "address": f"sol{i}", "smart_degen_count": i} for i in range(9)]
    sub = sorted(fresh, key=lambda x: x.get("smart_degen_count") or 0, reverse=True)
    enriched = sub[:ts_mod.SCORE_TOP_K]
    plain = sub[ts_mod.SCORE_TOP_K:]
    assert len(enriched) == 8 and len(plain) == 1
    assert plain[0]["smart_degen_count"] == 0


def test_watchlist_filter_pool_20byte():
    # poolId V4 (0x + 64 hex) = pola ghost K24/K95 -> WAJIB ditolak
    good = {"_chain": "robinhood", "_score": 90, "address": "0x" + "ab" * 20,
            "pool_address": "0x" + "cd" * 20, "symbol": "GOOD",
            "price": 2.01e-05, "market_cap": 20099.39}
    ghost = {"_chain": "robinhood", "_score": 90, "address": "0x" + "ab" * 20,
             "pool_address": "0x" + "cd" * 32, "symbol": "GHOST"}
    sol_tok = {"_chain": "sol", "_score": 90, "address": "Cz2YM1pump",
               "pool_address": "", "symbol": "SOL"}
    with tempfile.TemporaryDirectory() as td:
        ts_mod.WATCHLIST = Path(td) / "wl.json"
        n = ts_mod.write_watchlist([good, ghost, sol_tok])
        data = json.loads(ts_mod.WATCHLIST.read_text(encoding="utf-8"))
    assert n == 1 and list(data.keys()) == ["0x" + "ab" * 20]
    row = data["0x" + "ab" * 20]
    assert row["price_added"] == pytest.approx(2.01e-05)
    assert row["mcap_added"] == pytest.approx(20099.39)


def test_tok_url():
    assert ts_mod.tok_url({"_chain": "robinhood", "address": "0xabc"}) == \
        "https://gmgn.ai/robinhood/token/0xabc"
    assert ts_mod.tok_url({"_chain": "sol", "address": "Cz2pump"}) == \
        "https://pump.fun/Cz2pump"


def _tok_phase(mk_v, buys=50, sells=20, net=100.0, price=None):
    return {"mk": {"v": mk_v}, "buys_24h": buys, "sells_24h": sells,
            "net_buy_24h": net, "price": price if price is not None else mk_v[-1]}


def test_phase_dist_turun():
    # drop >30% dari puncak + tail turun + sells>buys&net<0 -> skor 3 DIST
    t = _tok_phase([10, 20, 15, 9, 7, 5], buys=10, sells=60, net=-100.0)
    assert ts_mod.phase_of(t) == ("DIST", 3)


def test_phase_dist_skor2():
    # tail turun + jual dominan, drop cuma ~18% -> DIST skor 2
    t = _tok_phase([10, 12, 11, 9.8], buys=10, sells=40, net=-50.0)
    assert ts_mod.phase_of(t) == ("DIST", 2)


def test_phase_acc_naik():
    # harga dekat puncak + beli dominan -> ACC
    t = _tok_phase([5, 8, 9, 10], buys=80, sells=20, net=200.0)
    assert ts_mod.phase_of(t) == ("ACC", 0)


def test_phase_neut():
    # drop 30% dari puncak tapi tail pulih & beli dominan -> NEUT (reclaim, bukan dist)
    t = _tok_phase([10, 5, 6.5, 7], buys=80, sells=20, net=100.0)
    assert ts_mod.phase_of(t) == ("NEUT", 1)


def test_phase_nodata():
    assert ts_mod.phase_of({"mk": None, "price": 0})[0] == "NODATA"
    assert ts_mod.phase_of({})[0] == "NODATA"


def test_fmt_tok_anotasi_fase():
    # fmt_tok menampilkan DIST tapi menyembunyikan NEUT/NODATA
    dist = _tok_phase([10, 20, 15, 9, 7, 5], buys=10, sells=60, net=-100.0)
    dist["symbol"] = "DISTX"
    assert "· DIST" in ts_mod.fmt_tok(dist)
    # NEUT (skor 1): drop 30% tapi pulih + beli dominan -> tanpa anotasi
    neut = _tok_phase([10, 5, 6.5, 7], buys=80, sells=20, net=100.0)
    neut["symbol"] = "NEUTX"
    out = ts_mod.fmt_tok(neut)
    assert "· ACC" not in out and "· NEUT" not in out and "· DIST" not in out


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
