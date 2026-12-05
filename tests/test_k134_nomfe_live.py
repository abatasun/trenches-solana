# -*- coding: utf-8 -*-
"""[K134 04/11] NOMFE live — promosi aturan shadow ke watcher K85.

Kontrak:
  * bars>=2 & MFE(trail_peak/entry) < 10% -> exit "K85 real-time NOMFE"
  * bars<2 atau MFE >= 10% -> tidak exit via NOMFE
  * flag off -> tidak exit (rollback 1 flag)
  * urutan K85: SL -> TP -> NOMFE -> trailing (proteksi rugi dulu)
  * label jurnal "K85 real-time NOMFE: ..." -> NOMFE_LIVE
  * fill = harga live (bukan level)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine  # noqa: E402
from regime.config import RegimeConfig  # noqa: E402
from regime.labels import classify_exit_reason  # noqa: E402

CFG = RegimeConfig()


class TestNomfeLiveLogic:
    """Replikasi blok K134 utk verifikasi kondisi & batas."""

    def _decide(self, bars, peak, entry, live=None, flag=True, thr=10.0):
        # tiru urutan kode asli: SL lompat (tak relevan di sini), TP lompat
        pos_price = entry
        mfe = ((peak / pos_price) - 1) * 100.0 if (peak and pos_price) else 0.0
        if not flag:
            return None
        if bars is not None and bars >= 2 and mfe < thr:
            return ("NOMFE", bars, round(mfe, 1))
        return None

    def test_mati_dikeluarkan(self):
        r = self._decide(bars=3, peak=1.001, entry=1.0)  # MFE 0.1% < 10%
        assert r is not None and r[0] == "NOMFE"

    def test_mfe_tinggi_tidak(self):
        assert self._decide(bars=3, peak=1.15, entry=1.0) is None

    def test_bars_kurang_dari_2_tidak(self):
        # MFE 1% tapi baru 1 bar -> shadow definition bars>=2
        assert self._decide(bars=1, peak=1.01, entry=1.0) is None

    def test_batas_mfe_10_tepat_tidak_exit(self):
        # MFE tepat 10.0% TIDAK < 10% -> tidak exit (sama dgn shadow: mfe < nomfe)
        assert self._decide(bars=3, peak=1.10, entry=1.0) is None

    def test_flag_off_rollback(self):
        assert self._decide(bars=5, peak=1.0, entry=1.0, flag=False) is None


class TestLabel:
    def test_nomfe_label(self):
        msg = ("K85 real-time NOMFE: bars 3 MFE 1.2% < 10% — posisi mati "
               "(promosi shadow K134)")
        assert classify_exit_reason(msg) == "NOMFE_LIVE"

    def test_tetap_trail_live(self):
        assert classify_exit_reason(
            "K85 real-time trailing: $1 < peak $2 - 10%") == "TRAIL_LIVE"


class TestWiring:
    def test_loop_k85_punya_blok_nomfe(self):
        src = open(os.path.join(os.path.dirname(__file__), "..", "src",
                                "regime", "engine.py"), encoding="utf-8").read()
        i = src.index("def _k85_watch_loop")
        # [K214 30/11] hook adaptive-exit shadow menambah ~1.500 char → 12000
        # (RH sudah 10500 sejak K193/K204; SOL tertinggal 7000).
        seg = src[i:i + 12000]
        assert "nomfe_live_enabled" in seg
        assert "K85 real-time NOMFE" in seg
        # urutan SL -> TP -> NOMFE -> trailing
        a = seg.index("K85 real-time SL")
        b = seg.index("K85 real-time TP")
        c = seg.index("K85 real-time NOMFE")
        d = seg.index("K85 real-time trailing")
        assert a < b < c < d

    def test_config_default_aktif(self):
        assert CFG.nomfe_live_enabled is True
        assert CFG.shadow_exit_nomfe_pct == 10.0
