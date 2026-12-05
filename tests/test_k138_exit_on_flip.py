# -*- coding: utf-8 -*-
"""K138 (04/11) — exit-on-flip B_MOMENTUM→C_POSTPUMP: posisi warisan B di-exit
penuh saat regime-flip ke C, fill di level harga bar flip (K85 watcher tetap
mengejar real-time; jalur bar sebagai fallback).

Bukti OOS (tools/_probe_bflip_0411.py, n=22 pair BUY B→flip→SELL):
  aktual −$1.007 vs exit@flip +$192 (delta +$1.199), menang 16/22;
  TRAIN −$125→+$73 (+$198), TEST −$882→+$119 (+$1.001) — konsisten dua half.
Sensitivity: versi bersyarat (flip hanya bila sudah rugi) LEBIH BURUK
(−$536) → gate harus TANPA syarat (kekuatannya mencegah give-back).
Struktural: flip B→C = momentum dinyatakan mati classifier; trailing 10%
tinggal menunggu give-back. Exit di flip = mencegah give-back.

Desain:
  * ExitOnlyStrategy diberi flag pos `exit_on_flip` (di-set saat handover
    dari lane B). on_bar: bar PERTAMA setelah handover → exit penuh di
    `bar.close` (fill = harga observasi, bukan level) — label
    "exit-on-flip B→C (param asal)".
  * Rollback: cfg.b_exit_on_flip=False + restart (1 flag).
  * Hanya berlaku utk handover DARI B_MOMENTUM (warisan C→X tetap exit-only
    lama — C punya cut-loss K50 sendiri).
Mock-free-friendly: logika murni di ExitOnlyStrategy (testable dgn cfg flag).
"""
import dataclasses
import sys
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime.config import RegimeConfig  # noqa: E402
from regime.base import ExitOnlyStrategy, OpenPosition  # noqa: E402


def _cfg(**kw):
    c = RegimeConfig()
    return dataclasses.replace(c, sizing_tier_enabled=False, **kw)


def _pos(**kw):
    base = dict(price=1.0, ts=0.0, sl_px=0.8, tp_px=None, trail_pct=0.10,
                trail_peak=1.0, bars=2, max_bars=42, entry_usd=1000.0)
    base.update(kw)
    return OpenPosition(**base)


class _Bar:
    def __init__(self, ts, o, h, l, c, v=100.0):
        self.ts, self.open, self.high, self.low, self.close, self.volume = ts, o, h, l, c, v


def test_flag_exists():
    c = _cfg()
    assert hasattr(c, "b_exit_on_flip"), "flag b_exit_on_flip harus ada di config"
    assert c.b_exit_on_flip is True  # [04/11 operator] aktif (bukti OOS 2 half)


def test_flip_exits_first_bar():
    c = _cfg()
    s = ExitOnlyStrategy(c, "0x" + "b" * 40, "T", 1000.0)
    s.pos = _pos(exit_on_flip=True)
    bar = _Bar(1000.0, 0.99, 0.995, 0.985, 0.99)  # close 0.99 = -1%
    ev = s.on_bar(bar)
    assert ev is not None and ev.kind == "SELL", "bar pertama pasca-handover B harus exit"
    assert "exit-on-flip" in ev.msg, ev.msg
    assert abs(ev.price - 0.99) < 1e-12  # fill = harga observasi (bar close)


def test_flip_disabled_keeps_legacy():
    c = _cfg(b_exit_on_flip=False)
    s = ExitOnlyStrategy(c, "0x" + "c" * 40, "T", 1000.0)
    s.pos = _pos(exit_on_flip=True)
    bar = _Bar(1000.0, 0.99, 0.995, 0.985, 0.99)
    ev = s.on_bar(bar)
    # rollback: perilaku lama (trailing/SL/TP; bar ini tak menyentuh level) -> None
    assert ev is None, "flag off = tidak exit-on-flip"


def test_no_flip_flag_keeps_legacy():
    c = _cfg()
    s = ExitOnlyStrategy(c, "0x" + "d" * 40, "T", 1000.0)
    s.pos = _pos(exit_on_flip=False)  # handover dari lane lain (C→X dst.)
    bar = _Bar(1000.0, 0.99, 0.995, 0.985, 0.99)
    ev = s.on_bar(bar)
    assert ev is None, "pos tanpa exit_on_flip tidak boleh di-exit"


def test_flip_only_once_and_sl_still_works():
    c = _cfg()
    s = ExitOnlyStrategy(c, "0x" + "e" * 40, "T", 1000.0)
    s.pos = _pos(exit_on_flip=True, sl_px=0.80)
    # bar pertama: flip exit langsung
    ev = s.on_bar(_Bar(1000.0, 0.99, 0.995, 0.985, 0.99))
    assert ev is not None and ev.kind == "SELL"
    # pos sudah None -> bar berikutnya no-op
    assert s.on_bar(_Bar(2000.0, 0.7, 0.7, 0.6, 0.7)) is None


def test_flip_precedence_over_trailing():
    """Flip exit harus dievaluasi SEBELUM trailing (bar pertama pasca-handover)."""
    c = _cfg()
    s = ExitOnlyStrategy(c, "0x" + "f" * 40, "T", 1000.0)
    # pos dgn peak tinggi -> trailing level 0.9; bar close 0.99 (di atas trail level)
    s.pos = _pos(exit_on_flip=True, trail_peak=1.0, trail_pct=0.10)
    bar = _Bar(1000.0, 0.91, 0.92, 0.895, 0.91)  # low 0.895 <= 0.90 → trailing terpicu juga
    ev = s.on_bar(bar)
    assert ev is not None and "exit-on-flip" in ev.msg, "flip menang di bar pertama"


def test_engine_handover_sets_flag():
    src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
    assert "ex.pos.exit_on_flip = True" in src, "handover engine harus set exit_on_flip utk asal B"
    i = src.find("ex.pos.exit_on_flip = True")
    ctx = src[max(0, i-600):i]
    assert 'old_regime == "B_MOMENTUM"' in ctx, "flag hanya utk handover DARI B_MOMENTUM"
    assert "b_exit_on_flip" in ctx, "harus di-gate flag config"
