# -*- coding: utf-8 -*-
"""[C 07/10] Unit test K97 — gate basis ENTRY vs harga pasar (pool milik bot).

Offline: probe di-inject; tidak ada jaringan; tidak menyentuh state/journal produksi.
"""
import csv
import dataclasses
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from regime import gate_log                      # noqa: E402
from regime.base import Event                    # noqa: E402
from regime.config import RegimeConfig           # noqa: E402
from regime.engine import (GATE_EPX, GATE_EPX_LOGGED,   # noqa: E402
                           _apply_entry_basis_gate)

POOL = "0xfad0b2c67dd7750f4f9392361ea1567db57b87ac015bfc519960089e73df2f15"
OTHER = "0x0000deadbeef0000deadbeef0000deadbeef0000deadbeef0000deadbeef0000"


class _St:
    token = POOL
    symbol = "MARIO"
    pool_address = POOL
    bar_src = "gmgn"
    bars_4h = [[1791360000, 1.43e-05, 1.44e-05, 1.31e-05, 1.31e-05, 10.0]]


def _cfg(**over):
    return dataclasses.replace(RegimeConfig(), **over)


def _buy(px=1.31e-05):
    return Event(kind="BUY", price=px, regime="D_MIGRATED", usd=1000.0, msg="entry")


class TestEntryBasisGate(unittest.TestCase):
    def setUp(self):
        GATE_EPX.clear()
        GATE_EPX_LOGGED.clear()
        self.st = _St()
        self.out = os.path.join(tempfile.mkdtemp(), "gate.csv")
        self._o = gate_log.OUT
        gate_log.OUT = self.out

    def tearDown(self):
        gate_log.OUT = self._o

    def _rows(self):
        if not os.path.exists(self.out):
            return []
        with open(self.out, encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))

    # 1 — basis cocok pool bot → OK, entry lolos di shadow
    def test_01_ok_shadow_lolos(self):
        ev = _apply_entry_basis_gate(
            _buy(), self.st, _cfg(),
            probe=lambda: {"price": 1.31e-05, "pair": POOL, "liq": 11290.0})
        self.assertEqual(ev.kind, "BUY")
        self.assertEqual(ev.ctx["gate"], "OK")
        r = self._rows()[0]
        self.assertEqual((r["verdict"], r["pool_hit"], r["enforced"]), ("OK", "1", "0"))

    # 2 — basis basi (kelas MARIO) di SHADOW → ditandai, entry TETAP jalan
    def test_02_stale_basis_shadow_hanya_ditandai(self):
        ev = _apply_entry_basis_gate(
            _buy(), self.st, _cfg(),
            probe=lambda: {"price": 1.589e-05, "pair": POOL, "liq": 11290.0})
        self.assertEqual(ev.kind, "BUY")
        self.assertEqual(ev.ctx["gate"], "STALE_BASIS")
        self.assertLess(ev.ctx["gate_dev"], -10)
        self.assertEqual(self._rows()[0]["verdict"], "STALE_BASIS")

    # 3 — ENFORCE → entry ditolak (NOTE), tercatat enforced=1
    def test_03_enforce_blok_stale_basis(self):
        ev = _apply_entry_basis_gate(
            _buy(), self.st, _cfg(gate_entry_enforce=True),
            probe=lambda: {"price": 1.589e-05, "pair": POOL, "liq": 11290.0})
        self.assertEqual(ev.kind, "NOTE")
        self.assertIn("K97", ev.msg)
        self.assertIn("STALE_BASIS", ev.msg)
        self.assertEqual(self._rows()[0]["enforced"], "1")

    # 4 — tepat di ambang (5,0%) → masih OK
    def test_04_ambang_inklusif(self):
        ev = _apply_entry_basis_gate(
            _buy(100.0), self.st, _cfg(gate_dev_pct=5.0),
            probe=lambda: {"price": 105.0, "pair": POOL, "liq": 1.0})
        self.assertEqual(ev.ctx["gate"], "OK")

    # 5 — probe error → FAIL-OPEN walau enforce (disengaja: gate basis ≠ gate uptime)
    def test_05_fail_open_probe_error(self):
        def boom():
            raise RuntimeError("DS 429")
        ev = _apply_entry_basis_gate(
            _buy(), self.st, _cfg(gate_entry_enforce=True), probe=boom)
        self.assertEqual(ev.kind, "BUY")
        self.assertEqual(ev.ctx["gate"], "OK_NO_DATA")
        self.assertEqual(self._rows()[0]["verdict"], "OK_NO_DATA")

    # 6 — harga pasar kosong → juga fail-open + tercatat
    def test_06_no_data_harga_kosong(self):
        ev = _apply_entry_basis_gate(
            _buy(), self.st, _cfg(gate_entry_enforce=True),
            probe=lambda: {"pair": POOL})
        self.assertEqual(ev.kind, "BUY")
        self.assertEqual(ev.ctx["gate"], "OK_NO_DATA")

    # 7 — pool bot tak ada di pasar, harga cocok pool lain → POOL_DRIFT
    def test_07_pool_drift(self):
        ev = _apply_entry_basis_gate(
            _buy(), self.st, _cfg(),
            probe=lambda: {"price": 1.315e-05, "pair": OTHER, "liq": 900.0})
        self.assertEqual(ev.ctx["gate"], "POOL_DRIFT")
        self.assertEqual(self._rows()[0]["pool_hit"], "0")

    # 8 — basis tak cocok siapa pun + enforce → OFF_MARKET ditolak
    def test_08_off_market_ditolak(self):
        ev = _apply_entry_basis_gate(
            _buy(), self.st, _cfg(gate_entry_enforce=True),
            probe=lambda: {"price": 3.0e-05, "pair": OTHER, "liq": 900.0})
        self.assertEqual(ev.kind, "NOTE")
        self.assertIn("OFF_MARKET", ev.msg)

    # 9 — 1 probe per (token, bar): 3 evaluasi bar sama → 1 probe, 1 baris log
    def test_09_cache_per_bar(self):
        n = {"c": 0}

        def pr():
            n["c"] += 1
            return {"price": 1.31e-05, "pair": POOL, "liq": 1.0}
        for _ in range(3):
            _apply_entry_basis_gate(_buy(), self.st, _cfg(), probe=pr)
        self.assertEqual(n["c"], 1)
        self.assertEqual(len(self._rows()), 1)

    # 10 — bar baru → probe ulang (cache tidak bocor lintas bar)
    def test_10_bar_baru_probe_ulang(self):
        n = {"c": 0}

        def pr():
            n["c"] += 1
            return {"price": 1.31e-05, "pair": POOL}
        _apply_entry_basis_gate(_buy(), self.st, _cfg(), probe=pr)
        self.st.bars_4h = [[1791374400, 1.0, 1.0, 1.0, 1.0, 1.0]]
        _apply_entry_basis_gate(_buy(), self.st, _cfg(), probe=pr)
        self.assertEqual(n["c"], 2)

    # 11 — log=False → tidak menulis apa pun (dipakai saat replay/dry-run)
    def test_11_log_false_senyap(self):
        _apply_entry_basis_gate(
            _buy(), self.st, _cfg(),
            probe=lambda: {"price": 1.31e-05, "pair": POOL}, log=False)
        self.assertEqual(self._rows(), [])

    # 12 — bukan BUY → dilewati tanpa probe/log
    def test_12_bukan_buy_dilewati(self):
        ev = _apply_entry_basis_gate(
            Event(kind="SELL", price=1.0, regime="D"), self.st, _cfg(),
            probe=lambda: {"price": 9.9, "pair": POOL})
        self.assertEqual(ev.kind, "SELL")
        self.assertEqual(self._rows(), [])

    # 13 — harga entry 0/None → dilewati (tidak ada basis utk dinilai)
    def test_13_entry_px_nol_dilewati(self):
        ev = _apply_entry_basis_gate(
            Event(kind="BUY", price=0.0, regime="D"), self.st, _cfg(),
            probe=lambda: {"price": 9.9, "pair": POOL})
        self.assertEqual(ev.kind, "BUY")
        self.assertEqual(self._rows(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
