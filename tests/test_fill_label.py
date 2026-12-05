# -*- coding: utf-8 -*-
"""[label 07/10] Unit test keterangan fill vs level nominal di msg SELL."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from regime.engine import _fill_label


class TestFillLabel(unittest.TestCase):
    def test_tp_retrace(self):
        self.assertEqual(_fill_label("TP +40%", 0.29, 40.0),
                         "TP +40% [fill +0.3% vs label +40.0%]")

    def test_sl_gap(self):
        self.assertEqual(_fill_label("SL 0.074806", -23.9, -20.0),
                         "SL 0.074806 [fill -23.9% vs label -20.0%]")

    def test_tanpa_label(self):
        self.assertEqual(_fill_label("timeout 84 bar", 5.0, None), "timeout 84 bar")

    def test_gap_kecil(self):
        self.assertTrue(_fill_label("x", -1.76, 0.0).endswith("[fill -1.8% vs label +0.0%]"))


if __name__ == "__main__":
    unittest.main()
