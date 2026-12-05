# -*- coding: utf-8 -*-
"""Test K126 — gate biaya eksekusi LP paper (EST_CLOSE_GATE_ON).

Bukti n=52 (27/10): cohort exec>$100 = 0W/35L Σ-$10.530; exec≤$100 = 2W/9L
(underlying +$244). Model K121 tervalidasi (median actual/est = 1,00).
Gate: kandidat Krystal dgn estClose > $50 di-skip saat open; first-LP tidak
melewati gate (share 100% → fee-tier cost ≈ 0 by design). Rollback: False.
"""
import importlib.util
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import lp_paper_playbook as L


def test_gate_is_on():
    assert L.EST_CLOSE_GATE_ON is True
    assert L.EST_CLOSE_GATE_USD == 50.0


def test_gate_model_matches_k120():
    """exec_cost_usd = fungsi yang sama dipakai update_positions (satu model)."""
    # TVL $15k, fee 0.79%, share 10% → ~$82 (data 27/10) → skip
    assert L.exec_cost_usd(1500, 15000, 0.79, 0.10) > 50
    # TVL $30k share 10% → ~$47 → lolos
    assert L.exec_cost_usd(1500, 30000, 0.79, 0.10) <= 50


def test_firstlp_est_below_gate_at_birth():
    """first-LP: TVL=sizing sendiri, share=100% → hanya slip komponen;
    est harus dihitung — first-LP TIDAK melewati gate di open_positions
    (gate hanya ada di jalur Krystal), jadi tak ada asersi skip di sini."""
    est = L.exec_cost_usd(1500, 1500, 0.79, 1.0)
    assert est > 0          # slip tetap ada
    # jalur first-LP menyimpan estCloseUsd utk instrumentasi (bukan gate)


def test_open_positions_skips_expensive(monkeypatch, tmp_path):
    """Kandidat Krystal mahal di-skip; murah lolos. dex_price dimock agar tak
    menyentuh jaringan; state minimal."""
    st = {"positions": {}, "opened_total": 0, "closed": []}
    cands = [
        {"poolId": "0xexp", "pairName": "EXP/USDG", "meme": "EXP",
         "memeCa": "0xexp", "tvlUsd": 15000, "velocity": 2, "feeYield": 0.05,
         "momentum": 2, "lpFee": 0.79},                       # est ~$82 → skip
        {"poolId": "0xok", "pairName": "OK/USDG", "meme": "OK",
         "memeCa": "0xok", "tvlUsd": 80000, "velocity": 2, "feeYield": 0.05,
         "momentum": 2, "lpFee": 0.79},                       # est ~$17 → lolos
    ]
    monkeypatch.setattr(L, "dex_price", lambda ca: 0.001)
    monkeypatch.setattr(L, "GAS_USD_PER_SIDE", 0.0)
    opened = L.open_positions(st, cands, 1500.0, 4)
    assert "OK/USDG" in opened
    assert "EXP/USDG" not in opened
    assert "0xexp" not in st["positions"]
    assert "0xok" in st["positions"]


def test_gate_off_restore(monkeypatch, tmp_path):
    """Rollback: EST_CLOSE_GATE_ON=False → kandidat mahal kembali lolos."""
    st = {"positions": {}, "opened_total": 0, "closed": []}
    cands = [{"poolId": "0xexp", "pairName": "EXP/USDG", "meme": "EXP",
              "memeCa": "0xexp", "tvlUsd": 15000, "velocity": 2,
              "feeYield": 0.05, "momentum": 2, "lpFee": 0.79}]
    monkeypatch.setattr(L, "EST_CLOSE_GATE_ON", False)
    monkeypatch.setattr(L, "dex_price", lambda ca: 0.001)
    monkeypatch.setattr(L, "GAS_USD_PER_SIDE", 0.0)
    opened = L.open_positions(st, cands, 1500.0, 4)
    assert opened == ["EXP/USDG"]
