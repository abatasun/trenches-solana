# -*- coding: utf-8 -*-
"""[DIAG 07/10 + L2] Unit test instrumentasi exit/entry — TANPA menyentuh produksi.

Uji: (1) field jejak `last_closed_pos` lolos round-trip state,
     (2) flag TP_LABEL_BAR_NO_HIT / TP_FILL_NE_TP_PX / BASIS_WARN,
     (3) L2: harga KEPUTUSAN vs harga FILL (FILL_NE_TRIGGER / RAW_OUTSIDE_BAR),
     (4) L2: migrasi header lama → kolom baru (baris lama TIDAK hilang),
     (5) robustness: input sampah tidak boleh raise.
"""
from __future__ import annotations

import csv
import glob
import os
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import regime.exit_diag as ed            # noqa: E402
from regime.state import TokenState      # noqa: E402


@dataclass
class Ev:
    kind: str = "SELL"
    price: float | None = 0.0004521
    outcome_pct: float | None = 23.09
    usd: float | None = 230.87
    msg: str = "TP +40%"
    regime: str = "D_MIGRATED"


class St:
    token = "0x724a163f0081fa"
    symbol = "TEST"
    strategy_regime = "D_MIGRATED"
    strategy_pos = None


class Pos:
    def __init__(self, price, tp, sl=None):
        self.price = price
        self.tp_px = tp
        self.sl_px = sl if sl is not None else price * 0.8


class DiagTest(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".csv")
        os.close(fd)
        os.remove(self.path)
        self._old = ed.DIAG
        ed.DIAG = Path(self.path)
        ed.MIGRATED = False          # global sekali-per-proses → reset tiap test
        self.st = St()

    def tearDown(self):
        ed.DIAG = self._old
        ed.MIGRATED = False
        _pat = os.path.join(os.path.dirname(self.path), Path(self.path).stem + "*")
        for p in glob.glob(_pat) + [self.path]:
            try:
                os.remove(p)
            except OSError:
                pass

    def _rows(self):
        with open(self.path, encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))

    # --- 1. state round-trip ---
    def test_last_closed_pos_survives_roundtrip(self):
        st = TokenState(token="0xt", symbol="T", pool_address="0xp")
        st.last_closed_pos = {"price": 0.0001, "tp_px": 0.00014}
        st.last_closed_ts = 1234.5
        back = TokenState.from_dict(st.to_dict())
        self.assertEqual(back.last_closed_pos, {"price": 0.0001, "tp_px": 0.00014})
        self.assertEqual(back.last_closed_ts, 1234.5)
        back2 = TokenState.from_dict({"token": "0xt", "symbol": "T",
                                      "pool_address": "0xp", "bogus": 1})
        self.assertFalse(hasattr(back2, "bogus"))

    # --- 2a. label TP tapi bar tidak menyentuh level + harga != tp_px ---
    def test_flag_tp_label_bar_no_hit_and_fill_ne_tp(self):
        pos = Pos(0.00004354, 0.00006096)          # basis wajar (1.40)
        bar = [1791360000, 4.4e-5, 4.5e-5, 4.3e-5, 4.4e-5, 100.0]
        ed.log_exit(Ev(price=0.00004402, outcome_pct=1.10, usd=10.98), self.st,
                    pos_dict={"price": pos.price, "tp_px": pos.tp_px, "sl_px": pos.sl_px},
                    bar=bar, entry_px_used=pos.price, live_px=0.00004402)
        r = self._rows()[0]
        self.assertEqual(r["bar_hit_tp"], "0")
        self.assertIn("TP_LABEL_BAR_NO_HIT", r["flag"])
        self.assertIn("TP_FILL_NE_TP_PX", r["flag"])
        self.assertNotIn("BASIS_WARN", r["flag"])
        self.assertAlmostEqual(float(r["tp_over_price"]), 1.4, places=2)

    # --- 2b. exit TP normal: bar sentuh level, harga == tp_px ---
    def test_flag_clean_tp_exit(self):
        pos = Pos(0.0003673, 0.0005142)
        bar = [1791360000, 5.0e-4, 5.7e-4, 4.9e-4, 5.2e-4, 100.0]
        ed.log_exit(Ev(price=0.0005142, outcome_pct=40.0, usd=400.0), self.st,
                    pos_dict={"price": pos.price, "tp_px": pos.tp_px},
                    bar=bar, entry_px_used=pos.price, live_px=0.0005142,
                    ev_price_raw=0.0005142, ev_pct_raw=40.0, ev_src="bar")
        r = self._rows()[0]
        self.assertEqual(r["bar_hit_tp"], "1")
        self.assertEqual(r["flag"], "")
        self.assertEqual(r["ev_pct"], "40.0")
        self.assertEqual(r["ev_src"], "bar")
        self.assertEqual(r["fill_vs_raw_pct"], "0.0")

    # --- 2c. basis tidak wajar (kelas K96) ---
    def test_flag_basis_warn_entry(self):
        pos = Pos(0.00004354, 0.00004402)     # tp/price = 1.011 → mencurigakan
        ed.log_entry(Ev(kind="BUY", msg="MIGRATED entry", price=pos.price),
                     self.st, pos=pos, regime="D_MIGRATED")
        r = self._rows()[0]
        self.assertEqual(r["kind"], "ENTRY")
        self.assertIn("ENTRY_BASIS_WARN", r["flag"])
        self.assertEqual(r["tp_over_price"], "1.011")

    # --- 2d. entry normal tidak di-flag ---
    def test_entry_normal_no_flag(self):
        ed.log_entry(Ev(kind="BUY", msg="MIGRATED entry"), self.st,
                     pos=Pos(0.0001, 0.00014), regime="D_MIGRATED")
        self.assertEqual(self._rows()[0]["flag"], "")

    # --- 3a. L2: fill ≠ harga keputusan (kasus trail: trigger 4.5733e-5, fill 4.163e-5) ---
    def test_l2_fill_ne_trigger_flagged(self):
        pos = Pos(3.39707e-05, 4.75589e-05)
        bar = [1791360000, 3.46852e-05, 5.71663e-05, 3.46852e-05, 4.17084e-05, 4144.3]
        ed.log_exit(Ev(price=4.163e-05, outcome_pct=22.547, usd=225.47,
                       msg="trailing 20% dari peak (exit-only)"), self.st,
                    pos_dict={"price": pos.price, "tp_px": pos.tp_px, "sl_px": pos.sl_px},
                    bar=bar, entry_px_used=pos.price, live_px=4.163e-05,
                    ev_price_raw=4.5733e-05, ev_pct_raw=34.63, ev_src="bar")
        r = self._rows()[0]
        self.assertIn("FILL_NE_TRIGGER", r["flag"])
        self.assertAlmostEqual(float(r["fill_vs_raw_pct"]), -8.97, places=1)
        self.assertEqual(r["ev_src"], "bar")
        self.assertAlmostEqual(float(r["ev_price_raw"]), 4.5733e-05, places=12)
        self.assertNotIn("RAW_OUTSIDE_BAR", r["flag"])   # trigger di dalam range bar

    # --- 3b. L2: fill == trigger → tanpa flag, delta 0 ---
    def test_l2_fill_eq_trigger_no_flag(self):
        pos = Pos(0.0001, 0.00014)
        bar = [1791360000, 1.05e-4, 1.2e-4, 1.0e-4, 1.1e-4, 10.0]
        ed.log_exit(Ev(price=1.1e-4, outcome_pct=10.0, usd=100.0,
                       msg="timeout 84 bar (exit-only)"), self.st,
                    pos_dict={"price": pos.price, "tp_px": pos.tp_px},
                    bar=bar, live_px=None,
                    ev_price_raw=1.1e-4, ev_pct_raw=10.0, ev_src="bar")
        r = self._rows()[0]
        self.assertNotIn("FILL_NE_TRIGGER", r["flag"])
        self.assertNotIn("RAW_OUTSIDE_BAR", r["flag"])

    # --- 3c. L2: harga keputusan di luar range bar → RAW_OUTSIDE_BAR ---
    def test_l2_raw_outside_bar_flagged(self):
        pos = Pos(0.0001, 0.00014)
        bar = [1791360000, 1.05e-4, 1.2e-4, 1.0e-4, 1.1e-4, 10.0]
        ed.log_exit(Ev(price=1.9e-4, outcome_pct=90.0, usd=900.0,
                       msg="TP +40%"), self.st,
                    pos_dict={"price": pos.price, "tp_px": pos.tp_px},
                    bar=bar, live_px=1.9e-4,
                    ev_price_raw=1.9e-4, ev_pct_raw=90.0, ev_src="bar")
        self.assertIn("RAW_OUTSIDE_BAR", self._rows()[0]["flag"])

    # --- 4. L2: migrasi header lama → kolom baru, baris lama dipertahankan ---
    def test_l2_legacy_header_migration_keeps_rows(self):
        legacy_cols = ["ts_wib", "kind", "token16", "sym", "regime", "msg",
                       "bar_ts", "bar_h", "bar_l", "bar_c", "pos_price", "tp_px",
                       "sl_px", "tp_over_price", "bar_hit_tp", "live_px",
                       "entry_px_used", "ev_price", "ev_pct", "ev_usd", "flag"]
        with open(self.path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=legacy_cols)
            w.writeheader()
            w.writerow({"ts_wib": "2026-10-07 17:25:20", "kind": "EXIT",
                        "token16": "0x4d066ab4d924b7", "msg": "trailing 20%",
                        "ev_pct": "22.547"})
        ed.log_entry(Ev(kind="BUY", msg="MIGRATED entry"), self.st,
                     pos=Pos(0.0001, 0.00014), regime="D_MIGRATED")
        rows = self._rows()
        self.assertEqual(len(rows), 2)                       # lama + baru
        self.assertEqual(rows[0]["token16"], "0x4d066ab4d924b7")   # lama utuh
        self.assertEqual(rows[0]["ev_pct"], "22.547")
        self.assertEqual(rows[0]["ev_src"], "")              # kolom baru dikosongkan
        self.assertEqual(rows[1]["kind"], "ENTRY")
        # header file = COLS (urutan baru)
        with open(self.path, encoding="utf-8-sig") as f:
            self.assertEqual(f.readline().strip().lstrip("\ufeff").split(","), ed.COLS)
        _pat = os.path.join(os.path.dirname(self.path),
                            Path(self.path).stem + "_legacy_*" + Path(self.path).suffix)
        self.assertEqual(len(glob.glob(_pat)), 1)    # arsip legacy dibuat

    # --- 6. [B 07/10] identitas pool + sumber bar ikut tercatat ---
    def test_b_pool_identity_recorded_on_exit(self):
        class StPool(St):
            pool_address = "0x0bd7a1b1f0e1a4c94b0c5e11a5f0d0e5c1b2a3d4"
            liquidity_usd = 5771.5
            pool_created_ts = 1790000000.0
            now_ts = 1790072000.0            # +20 j
            bar_src = "gmgn"
        ed.log_exit(Ev(price=1.3e-5, outcome_pct=-12.12, usd=-121.17, msg="SL -20%"),
                    StPool, pos_dict={"price": 1.49e-5, "tp_px": 2.086e-5},
                    bar=[1791360000, 1.5e-5, 1.6e-5, 1.2e-5, 1.3e-5, 10.0], ev_src="bar")
        r = self._rows()[0]
        self.assertEqual(r["pool"], "0x0bd7a1b1f0e1a4c94b0c5e11a5f0d0e5c1b2a3d4")
        self.assertEqual(r["liq_usd"], "5771.5")
        self.assertEqual(r["pool_age_h"], "20.0")
        self.assertEqual(r["bar_src"], "gmgn")

    def test_b_entry_records_pool_too(self):
        class StPool(St):
            pool_address = "0xabc"
            liquidity_usd = 100.0
            pool_created_ts = None
            now_ts = 1790000000.0
            bar_src = "gecko"
        ed.log_entry(Ev(kind="BUY", msg="MIGRATED entry"), StPool,
                     pos=Pos(0.0001, 0.00014), regime="D_MIGRATED")
        r = self._rows()[0]
        self.assertEqual(r["pool"], "0xabc")
        self.assertEqual(r["bar_src"], "gecko")
        self.assertEqual(r["pool_age_h"], "")      # tanpa pool_created_ts → kosong, no raise

    def test_b_pool_fields_safe_without_attrs(self):
        ed.log_exit(Ev(msg="timeout 84 bar"), self.st, pos_dict={"price": 1e-4}, bar=None)
        r = self._rows()[0]
        self.assertEqual(r["pool"], "")
        self.assertEqual(r["bar_src"], "")
        self.assertEqual(r["pool_age_h"], "")

    # --- 7. [B] migrasi header 25 kol (versi live pra-B) → 29 kol, baris utuh ---
    def test_b_migrate_25col_header_keeps_rows(self):
        legacy = [c for c in ed.COLS if c not in ("pool", "liq_usd", "pool_age_h", "bar_src")]
        with open(self.path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=legacy)
            w.writeheader()
            w.writerow({"ts_wib": "2026-10-07 17:25:20", "kind": "EXIT",
                        "token16": "0x4d066ab4d924b7", "ev_pct": "22.547"})
        ed.log_entry(Ev(kind="BUY"), self.st, pos=Pos(0.0001, 0.00014), regime="D")
        rows = self._rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["token16"], "0x4d066ab4d924b7")
        self.assertEqual(rows[0]["ev_pct"], "22.547")
        self.assertEqual(rows[0]["pool"], "")       # kolom baru dikosongkan
        with open(self.path, encoding="utf-8-sig") as f:
            self.assertEqual(f.readline().strip().lstrip("\ufeff").split(","), ed.COLS)

    # --- 5. robustness: input sampah tidak raise, tidak nulis baris rusak ---
    def test_garbage_input_safe(self):
        ed.log_exit(None, self.st, pos_dict=None, bar=None)
        ed.log_exit(Ev(msg=""), self.st, pos_dict={"price": "x", "tp_px": None},
                    bar=("bukan", "bar"), ev_price_raw="zz", ev_pct_raw=object())
        ed.log_entry(None, self.st, pos=None, regime="")
        for r in self._rows():
            self.assertIn(r["kind"], ("EXIT", "ENTRY"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
