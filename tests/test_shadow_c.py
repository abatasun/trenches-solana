# -*- coding: utf-8 -*-
"""[A 07/10] Unit test lane shadow C — jurnal terpisah, kolom sama, field state aman."""
import csv
import os
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from regime import engine
from regime.base import Event
from regime.config import RegimeConfig
from regime.state import TokenState

HDR = ("ts,token,symbol,regime,event_kind,price,usd,outcome_pct,msg,holders_delta,lower_high_count,"
       "absorb_bars,retrace_pct,vol_ratio,mcap_usd,entry_cost_pct,exit_cost_pct,bars_to_mfe,mfe_pct,"
       "executor_regime,holders_at_exit,liq_ratio_exit,vol_ratio_exit\n")


class TestShadowLane(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.j = pathlib.Path(d) / "main.csv"
        self.s = pathlib.Path(d) / "shadow.csv"
        self._j, self._s = engine.JOURNAL, engine.SHADOW_JOURNAL
        engine.JOURNAL, engine.SHADOW_JOURNAL = self.j, self.s
        self.j.write_text(HDR, encoding="utf-8")
        # C3: migrasi header (kolom on-chain aditif) supaya skema acuan = jurnal nyata
        engine._journal_init()

    def tearDown(self):
        engine.JOURNAL, engine.SHADOW_JOURNAL = self._j, self._s

    def rows(self):
        return list(csv.DictReader(open(self.s, encoding="utf-8-sig")))

    def test_header_sama_dgn_jurnal_utama(self):
        ev = Event(kind="BUY", price=0.001, usd=1000.0, regime="C_POSTPUMP", msg="entry C")
        engine._shadow_journal_write("0xabc1234567890123", "TKN", "C_POSTPUMP", ev,
                                     ctx={"mcap_usd": 12345}, cfg=None)
        r = self.rows()
        self.assertEqual(len(r), 1)
        self.assertTrue(r[0]["msg"].startswith("[SHADOW C]"))
        self.assertEqual(r[0]["event_kind"], "BUY")
        # C3: invarian = skema shadow SAMA dgn jurnal utama (bukan konstanta beku)
        self.assertEqual(self.s.read_text(encoding="utf-8-sig").splitlines()[0],
                         self.j.read_text(encoding="utf-8-sig").splitlines()[0])

    def test_jurnal_utama_tidak_tersentuh(self):
        ev = Event(kind="BUY", price=0.001, usd=1000.0, regime="C_POSTPUMP", msg="entry C")
        engine._shadow_journal_write("0xabc1234567890123", "TKN", "C_POSTPUMP", ev, ctx={}, cfg=None)
        self.assertEqual(len(self.j.read_text(encoding="utf-8").splitlines()), 1)
        self.assertEqual(len(self.s.read_text(encoding="utf-8").splitlines()), 2)

    def test_sell_usd_dihitung_ulang(self):
        ev = Event(kind="SELL", price=0.002, usd=0.0, regime="C_POSTPUMP", msg="TP", outcome_pct=40.0)
        engine._shadow_journal_write("0xabc1234567890123", "TKN", "C_POSTPUMP", ev, ctx={}, cfg=RegimeConfig())
        self.assertAlmostEqual(float(self.rows()[-1]["usd"]), 400.0, places=2)

    def test_field_state_roundtrip(self):
        st = TokenState.from_dict({"token": "0xabc", "symbol": "TKN", "pool_address": "0xpool",
                                   "shadow_pos": {"price": 1e-05, "sl_px": 8e-06}})
        self.assertEqual(st.shadow_pos["price"], 1e-05)
        self.assertIn("shadow_pos", st.to_dict())
        self.assertIsNone(TokenState.from_dict({"token": "0xdef", "symbol": "X",
                                                "pool_address": "0xp"}).shadow_pos)

    def test_flag_ada_dan_bool(self):
        # [A 07/10] ini SAKLAR operasional (bukan konstanta) — jangan dipatok nilainya,
        # cukup pastikan ada & bool supaya lane shadow bisa on/off dgn satu flag.
        self.assertIsInstance(RegimeConfig().c_entry_disabled, bool)


if __name__ == "__main__":
    unittest.main()
