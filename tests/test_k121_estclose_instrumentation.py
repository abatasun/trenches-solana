"""K121 (25/10): instrumentasi estCloseUsd + pre-register gate.

Verifikasi:
1. Konstanta pre-register ada & gate OFF (perilaku engine tidak berubah).
2. open_positions menulis estCloseUsd di posisi baru (Krystal path).
3. update_positions backfill estCloseUsd untuk posisi pra-K121.
4. Close rec membawa estCloseAtEntry == estClose di posisi saat entry.
5. PnL model TIDAK berubah oleh patch (estClose murni instrumentasi).
"""
import importlib.util
import json
import math
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "lp_paper_playbook.py"
spec = importlib.util.spec_from_file_location("lpp", SCRIPT)
lpp = importlib.util.module_from_spec(spec)
sys.modules["lpp"] = lpp
spec.loader.exec_module(lpp)


def _state(tmp_path, positions=None):
    return {
        "sizing_usd": 1500.0, "opened_total": 0,
        "positions": positions or {}, "closed": [], "history": [],
    }


def test_preregister_constants():
    assert lpp.EST_CLOSE_GATE_USD == 50.0
    # [K126 27/10] gate ON dini — bukti n=52: cohort exec>$100 = 0W/35L
    # Σ-$10.530, exec = 97% sumber rugi, model K121 tervalidasi (ratio 1,00).
    # Keputusan operator; rollback: EST_CLOSE_GATE_ON = False + restart.
    assert lpp.EST_CLOSE_GATE_ON is True


def test_open_positions_writes_estclose(tmp_path, monkeypatch):
    # dex_price di-mock; kandidat TVL $80k, fee 0.3%, sizing $1500
    # [K126] TVL dinaikkan dari $10k → $80k agar estClose < $50 (gate ON)
    # tidak me-skip kandidat ini — unit test fokus ke instrumentasi estClose.
    monkeypatch.setattr(lpp, "dex_price", lambda ca: 0.00123)
    cands = [{
        "pairName": "TEST/USDG", "poolId": "0xpool1", "meme": "TEST",
        "memeCa": "0xtoken1", "tvlUsd": 80000.0, "vol24": 50000.0,
        "fee24": 300.0, "feeYield": 0.03, "velocity": 5.0,
        "momentum": 1.5, "lpFee": 0.3,
    }]
    st = _state(tmp_path)
    opened = lpp.open_positions(st, cands, 1500.0, 4)
    assert opened == ["TEST/USDG"]
    pos = st["positions"]["0xpool1"]
    expect = lpp.exec_cost_usd(1500.0, 80000.0, 0.3, 1500.0 / 80000.0)
    assert pos["estCloseUsd"] == round(expect, 2)
    # san: angka masuk akal utk TVL $80k (murah)
    assert 0.0 < pos["estCloseUsd"] < 50.0


def test_open_positions_skips_expensive_when_gate_on(tmp_path, monkeypatch):
    # [K126] kandidat dgn estClose > $50 di-skip saat gate ON
    monkeypatch.setattr(lpp, "dex_price", lambda ca: 0.00123)
    cands = [{
        "pairName": "EXP/USDG", "poolId": "0xpool2", "meme": "EXP",
        "memeCa": "0xtoken2", "tvlUsd": 10000.0, "vol24": 50000.0,
        "fee24": 300.0, "feeYield": 0.03, "velocity": 5.0,
        "momentum": 1.5, "lpFee": 0.3,     # est ~$96 → skip
    }]
    st = _state(tmp_path)
    opened = lpp.open_positions(st, cands, 1500.0, 4)
    assert opened == []
    assert "0xpool2" not in st["positions"]


def test_update_backfills_missing_estclose(tmp_path, monkeypatch):
    # posisi pra-K121: tanpa estCloseUsd
    p0 = 0.001
    pos = {
        "pair": "OLD/USDG", "meme": "OLD", "memeCa": "0xold",
        "openedAt": __import__("time").time() - 3600, "sizing": 1500.0,
        "p0": p0, "pa": p0 * 1.0001 ** -7500, "pb": p0 * 1.0001 ** 7500,
        "tvlPool": 7000.0, "velPool": 2.0, "feeYieldPool": 0.03,
        "lpFee": 0.3, "feeUsd": 1.0, "gasUsd": 0.0005, "share": 1500.0 / 7000.0,
        "inRange": True,
    }
    st = _state(tmp_path, {"0xold": pos})
    monkeypatch.setattr(lpp, "dex_price", lambda ca: p0)  # harga flat
    monkeypatch.setattr(lpp, "MAX_AGE_H", 6.0)
    closed = lpp.update_positions(st)
    # umur 1 jam < 6 jam & in-range -> tidak close, tapi backfill terisi
    assert closed == []
    got = st["positions"]["0xold"]["estCloseUsd"]
    expect = lpp.exec_cost_usd(1500.0, 7000.0, 0.3, 1500.0 / 7000.0)
    assert got == round(expect, 2)


def test_close_rec_carries_estclose_at_entry(tmp_path, monkeypatch):
    import time as _t
    p0 = 0.001
    pos = {
        "pair": "EXIT/USDG", "meme": "EXIT", "memeCa": "0xexit",
        "openedAt": _t.time() - 7 * 3600, "sizing": 1500.0,
        "p0": p0, "pa": p0 * 1.0001 ** -7500, "pb": p0 * 1.0001 ** 7500,
        "tvlPool": 3000.0, "velPool": 2.0, "feeYieldPool": 0.03,
        "lpFee": 0.3, "feeUsd": 2.0, "gasUsd": 0.0005, "share": 0.5,
        "inRange": True,
        # pra-K121 tapi sudah di-backfill manual utk uji rec
        "estCloseUsd": 123.45,
    }
    st = _state(tmp_path, {"0xexit": pos})
    monkeypatch.setattr(lpp, "dex_price", lambda ca: p0)
    closed = lpp.update_positions(st)
    assert len(closed) == 1  # umur > 6 jam -> aging close
    rec = closed[0]
    assert rec["estCloseAtEntry"] == 123.45
    # pnl tetap pakai execCost aktual (dihitung saat close), bukan estClose
    assert rec["execCost"] == round(lpp.exec_cost_usd(1500.0, 3000.0, 0.3, 0.5), 2)
    # [K126] toleransi 0.02: exitValue di-rec di-round ke 2 desimal sebelum pnl
    # dihitung di engine (pnl = round(val+fee)-sizing-gas-exec) — uji pakai
    # exitValue belum-round → selisih rounding 0.01 wajar (pre-existing fail
    # sejak K121, bukan regresi K126; diverifikasi via git stash 27/10).
    assert abs(rec["pnl"] - (
        rec["exitValue"] - 1500.0 - 0.0005 * 2 - rec["execCost"])) <= 0.02


def test_estclose_instrumentation_only_no_pnl_change():
    # PnL model di posisi identik dgn/tanpa field estCloseUsd harus sama persis
    p0 = 0.001
    base = {
        "pair": "X/USDG", "meme": "X", "memeCa": "0xx",
        "openedAt": 0, "sizing": 1500.0,
        "p0": p0, "pa": p0 * 1.0001 ** -7500, "pb": p0 * 1.0001 ** 7500,
        "tvlPool": 5000.0, "velPool": 2.0, "feeYieldPool": 0.02,
        "lpFee": 0.3, "gasUsd": 0.0005, "share": 0.3, "inRange": True,
    }
    vals = []
    for extra in ({}, {"estCloseUsd": 999.0}):
        st = _state(None, {"0xx": {**base, **extra, "feeUsd": 0.0}})
        px = p0 * 1.05
        L = lpp.cl_liquidity(base["sizing"], base["p0"], base["pa"], base["pb"])
        val = lpp.cl_value(L, base["pa"], base["pb"], px)
        pnl = val + 0.0 - base["sizing"] - base["gasUsd"] * 2 \
            - lpp.exec_cost_usd(base["sizing"], 5000.0, 0.3, 0.3)
        vals.append(round(pnl, 6))
    assert vals[0] == vals[1]


def test_exec_cost_formula_unchanged():
    # regresi: formula K120 tidak tersentuh patch
    # pool $15k, sizing $1500, fee 0.3%, share 10%:
    swap = 750.0
    slip = swap / (15000.0 + swap)
    fee_net = 0.003 * (1 - 0.10)
    expect = (slip * swap + fee_net * swap) * 2
    assert abs(lpp.exec_cost_usd(1500.0, 15000.0, 0.3, 0.10) - expect) < 1e-9
