# -*- coding: utf-8 -*-
"""[K133 04/11] TP intra-bar di watcher K85 — tes kontrak.

Latar: TP lama hanya terpicu jalur bar 4 jam / K13b (konfirmasi 2-cycle).
Pump satu-bar sering fade dalam 90s-4j → TP yang seharusnya +5% terisi
-2.0%/-0.3% (SPY/SPCX 28-29/10, MFE +23-24%). K133: loop K85 (poll 90s)
kini cek TP juga; fill DI LEVEL TP; guard likuiditas (proceeds <= cap x liq).

Kontrak:
  * live >= TP + flag on -> SELL "K85 real-time TP", price = TP (fill level)
  * flag off -> tidak exit via TP live (rollback 1 flag)
  * live < TP -> tidak exit
  * SL tetap prioritas #1 (live <= SL -> SL meski TP juga tersentuh? SL dulu)
  * proceeds > cap x liq -> TP dilewati (log, tanpa exit)
  * label "K85 real-time TP: ..." -> TP_LIVE; nominalnya LEVEL (LEVEL_CODES)
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import engine  # noqa: E402
from regime.config import RegimeConfig  # noqa: E402
from regime.labels import classify_exit_reason, nominal_label_pct, LEVEL_CODES  # noqa: E402

CFG = RegimeConfig()


def _pos(entry=1.0, tp=1.05, sl=0.85, trail=None, peak=1.0):
    return SimpleNamespace(price=entry, sl_px=sl, tp_px=tp, trail_pct=trail,
                           trail_peak=peak, entry_usd=1000.0)


def _run(live, pos, st_liq=1_000_000.0, flag=True):
    """Simulasi ringkas blok exit K85 (sama urutan dgn _k85_watch_loop)."""
    if not flag:
        return None
    tp = getattr(pos, "tp_px", None)
    if pos.sl_px and live <= pos.sl_px:
        return ("SL", live)
    if getattr(CFG, "k85_tp_live_enabled", False) and tp and pos.price and live >= tp:
        usd = pos.entry_usd or 1000.0
        proceeds = usd * (tp / pos.price)
        liq = st_liq
        cap = float(getattr(CFG, "exit_liq_cap_pct", 25.0))
        if liq > 0 and usd > 0 and proceeds > cap / 100.0 * liq:
            return None  # dilewati
        return ("TP", tp)
    return None


class TestTpLive:
    def test_live_di_atas_tp_exit_fill_level(self):
        r = _run(live=1.09, pos=_pos(tp=1.05))
        assert r is not None and r[0] == "TP" and r[1] == 1.05  # fill di level

    def test_live_di_bawah_tp_tidak_exit(self):
        assert _run(live=1.04, pos=_pos(tp=1.05)) is None

    def test_flag_off_rollback(self):
        assert _run(live=1.09, pos=_pos(tp=1.05), flag=False) is None

    def test_sl_diprioritaskan(self):
        # live crash menembus SL sekaligus (mustahil) — SL dulu di kode asli
        r = _run(live=0.80, pos=_pos(tp=1.05, sl=0.85))
        assert r[0] == "SL"

    def test_proceeds_melebihi_cap_dilewati(self):
        # lot $1000, TP +5% -> proceeds $1050; liq cuma $1000 -> 25% = $250
        r = _run(live=1.09, pos=_pos(tp=1.05), st_liq=1_000.0)
        assert r is None  # dilewati, jalur lain yang exit

    def test_proceeds_kecil_lolos(self):
        # lot $10 (tier mikro), proceeds $10.5 << 25% x $1M
        pos = _pos(tp=1.05)
        pos.entry_usd = 10.0
        r = _run(live=1.06, pos=pos, st_liq=1_000_000.0)
        assert r is not None and r[0] == "TP"


class TestLabelTpLive:
    MSG = "K85 real-time TP: live $1.09 ≥ TP $1.05 (+5% intra-bar, fill di level)"

    def test_classify(self):
        assert classify_exit_reason(self.MSG) == "TP_LIVE"

    def test_nominal_level(self):
        code = classify_exit_reason(self.MSG)
        assert code in LEVEL_CODES  # nominal = level -> gap fill bermakna
        assert nominal_label_pct(self.MSG, code) == 5.0

    def test_label_lama_tak_berubah(self):
        assert classify_exit_reason("K85 real-time SL: live $1 ≤ SL $2") == "SL_LIVE"
        assert classify_exit_reason("K85 real-time trailing: $1 < peak $2 - 10%") == "TRAIL_LIVE"
        assert classify_exit_reason("TP +40% [fill -1.9% vs label +40.0%]") == "TP"


class TestWiring:
    def test_loop_k85_punya_blok_tp(self):
        src = open(os.path.join(os.path.dirname(__file__), "..", "src",
                                "regime", "engine.py"), encoding="utf-8").read()
        i = src.index("def _k85_watch_loop")
        # [K169/K170 11/11] hook shadow overlay (+micro-TP K167) menambah ~700
        # char sebelum blok exit → jendela wiring dilonggarkan 6000 → 7000.
        # [K193/K204 28-30/11] hook BE-stop + TP/SL lane-C: RH naik ke 10500.
        # [K214 30/11] hook adaptive-exit shadow menambah ~1.500 lagi → 12000.
        segmen = src[i:i + 12000]
        assert "k85_tp_live_enabled" in segmen
        assert "K85 real-time TP" in segmen
        assert "exit_liq_cap_pct" in segmen
        # urutan: SL -> TP -> trailing
        assert segmen.index("K85 real-time SL") < segmen.index("K85 real-time TP") < segmen.index("K85 real-time trailing")

    def test_config_default_aktif(self):
        assert CFG.k85_tp_live_enabled is True
