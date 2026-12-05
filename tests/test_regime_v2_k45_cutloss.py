# -*- coding: utf-8 -*-
"""K45 test — cut-loss dini C_POSTPUMP.

Logika: posisi C berumur >= c_cutloss_bars (2 bar) yang MFE-nya belum pernah
mencapai c_cutloss_mfe_pct (10%) → exit di -12% (bukan menunggu SL -35%).
Bukti journal: 14 SL C "tidak pernah bangun" net -$3.700 (cut dini hemat
~$3.220); false-positive nyaris nol (1 dari 41 win sempat MFE<10).

[K112 24/10] cutloss_enabled=False (default, keputusan operator: SL regime +
sizing tier K104 sudah jadi jaring risiko). Logika jalur tetap diuji via
dataclasses.replace(cutloss_enabled=True) supaya tidak membusuk saat rollback.
"""
import os
import sys
import types
import dataclasses

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime.config import RegimeConfig
from regime.strategies_v2 import PostPumpStrategy


class Bar:
    """Bar fixture — ts WAJIB naik tiap bar.

    FIX 07/10 (`base._tick_bar`): `bars` hanya naik saat bar 4h BARU
    (`bar.ts != last_bar_ts`). Fixture lama (ts=0 semua) bikin bars mentok 0
    → gerbang K45 `bars >= c_cutloss_bars` (2) tak pernah lulus → tes merah
    padahal kode benar (live: baris "cut-loss dini 12%" ada di jurnal).
    """

    _ts = 0

    def __init__(self, o, h, l, c, vol=1000.0):
        self.open, self.high, self.low, self.close, self.volume = o, h, l, c, vol
        Bar._ts += 14400                      # +4 jam per bar (kline 4h)
        self.ts = Bar._ts


def _mk(enabled=False):
    cfg = RegimeConfig()
    if not enabled:
        # K112 keadaan live: pastikan memang off (kalau default berubah, tes ini
        # harus di-update — itu memang fungsi tes lock).
        assert cfg.cutloss_enabled is False, "K112: default cutloss_enabled berubah"
    else:
        cfg = dataclasses.replace(cfg, cutloss_enabled=True)
    s = PostPumpStrategy(cfg, "0xTEST", "TST", 1000.0)
    entry = 0.0100
    from regime.base import OpenPosition
    s.pos = OpenPosition(price=entry, ts=0,
                         tp_px=entry * (1 + cfg.c_tp_keep / 100),
                         sl_px=entry * (1 + cfg.c_micro_sl / 100),  # c_micro_sl negatif (-35)
                         trail_pct=cfg.c_trail_pct / 100, trail_peak=entry,
                         bars=0, max_bars=cfg.c_max_hold_bars,
                         mfe_pct=0.0, mfe_bars=0, entry_cost_pct=None)
    return s, cfg


def test_weak_position_cut_early():
    """K112 live: cut dini OFF → posisi lemah TIDAK di-cut (SL regime yang jaga).
    Logika jalur K45 diuji terpisah dgn enabled=True."""
    s, cfg = _mk(enabled=False)
    b1 = Bar(0.0100, 0.0105, 0.0098, 0.0099)   # MFE 5% <10
    out1 = s.on_bar(b1)
    assert s.pos is not None
    b2 = Bar(0.0099, 0.0099, 0.0086, 0.0087)   # low 0.0086 <= -12% (0.0088)
    out2 = s.on_bar(b2)
    assert out2 is None or "cut-loss" not in out2.msg, out2
    # (posisi mungkin tetap terbuka — SL -35% yang akan menutup nanti)


def test_weak_position_cut_early_logic_when_enabled():
    """Logika K45 (rollback K112): enabled=True → cut -12% jalan lagi."""
    s, cfg = _mk(enabled=True)
    b1 = Bar(0.0100, 0.0105, 0.0098, 0.0099)   # MFE 5% <10
    out1 = s.on_bar(b1)
    assert s.pos is not None  # bar1 belum cut (bars=1 < 2)
    b2 = Bar(0.0099, 0.0099, 0.0086, 0.0087)   # low 0.0086 <= -12% (0.0088)
    out2 = s.on_bar(b2)
    assert out2 is not None and "cut-loss" in out2.msg, out2
    assert s.pos is None


def test_strong_position_not_cut():
    """Bar1 naik ke MFE>=10% → cut dini tidak pernah terpicu."""
    s, cfg = _mk()
    # [K-P4 13/10] low 0,0098 DULU aman karena trail dinilai pada CLOSE; kini trail
    # intra-bar (low <= level) sehingga wick 0,0098 (trail 10% dari peak 0,0112 =
    # 0,01008) akan menutup posisi lewat TRAIL — bukan lewat cut K50 yang diuji di
    # sini. Low dinaikkan ke 0,0102 agar tes tetap spesifik menguji cut dini.
    b1 = Bar(0.0100, 0.0112, 0.0102, 0.0110)   # MFE 12% >= 10 (bukan cut-loss)
    s.on_bar(b1)
    assert s.pos is not None
    assert s.pos.mfe_pct >= 10
    # turun tajam pun tetap lewat jalur SL/trail, bukan cut dini
    b2 = Bar(0.0110, 0.0110, 0.0080, 0.0081)
    out2 = s.on_bar(b2)
    if out2 is not None:
        assert "cut-loss" not in out2.msg


def test_recovery_not_cut():
    """Bar1 lemah, bar2 rebound MFE>=10 → cut dini tidak jalan (bars>=2, MFE sudah >=10)."""
    s, cfg = _mk()
    b1 = Bar(0.0100, 0.0105, 0.0098, 0.0099)   # MFE 5%
    s.on_bar(b1)
    b2 = Bar(0.0099, 0.0115, 0.0097, 0.0112)   # MFE jadi 15% >= 10
    out2 = s.on_bar(b2)
    # MFE>=10 → tidak cut; boleh TP/trail/None
    if out2 is not None:
        assert "cut-loss" not in out2.msg
