"""Tests K4/K5 — handover regime + ExitOnlyStrategy (kajian 0xcde4d3 01/09).

K4: strategy TIDAK dibuat fresh saat regime change (strategy lama hidup dgn
    param regime lama di bawah label baru) → ExitOnlyStrategy utk pos terbuka.
K5: restore B trailing pos (tp_px=None) ke PostPumpStrategy → TypeError
    '>=' float vs NoneType (14 error live) → guard tp_px + restore ke ExitOnly.
"""
import sys
from pathlib import Path

import csv
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from regime.base import ExitOnlyStrategy, OpenPosition, RegimeStrategy
from regime.strategies_v2 import PostPumpStrategy
from regime.config import RegimeConfig
from regime.state import Bar4H


def _cfg():
    return RegimeConfig()


def _bar(ts, o, h, l, c, v=1000.0):
    return Bar4H(ts, o, h, l, c, v)


# ═════════ ExitOnlyStrategy: kelola pos warisan dgn param asal ═════════
def test_exit_only_no_entry():
    """ExitOnly TANPA pos → tidak pernah entry."""
    s = ExitOnlyStrategy(_cfg(), "0xT", "T", 1000.0)
    assert s.on_bar(_bar(1000, 1.0, 1.1, 0.9, 1.05)) is None
    assert s.pos is None


def test_exit_only_trail_uses_pos_param():
    """B/D pos: trailing pakai trail_pct & trail_peak DARI POS, bukan cfg."""
    s = ExitOnlyStrategy(_cfg(), "0xT", "T", 1000.0)
    s.pos = OpenPosition(price=1.0, ts=1, sl_px=0.85,
                         trail_pct=0.15, trail_peak=1.20)
    # close 1.0 < trail 1.02 (=1.20*0.85) → exit trailing
    ev = s.on_bar(_bar(1000, 1.05, 1.05, 0.99, 1.00))
    assert ev is not None and ev.kind == "SELL"
    assert "trailing" in ev.msg and "exit-only" in ev.msg


def test_exit_only_sl_uses_pos_param():
    s = ExitOnlyStrategy(_cfg(), "0xT", "T", 1000.0)
    s.pos = OpenPosition(price=1.0, ts=1, sl_px=0.85)
    ev = s.on_bar(_bar(1000, 0.90, 0.90, 0.80, 0.85))
    assert ev is not None and ev.outcome_pct == pytest.approx(-15.0)


def test_exit_only_tp_when_tp_px_set():
    s = ExitOnlyStrategy(_cfg(), "0xT", "T", 1000.0)
    s.pos = OpenPosition(price=1.0, ts=1, sl_px=0.60, tp_px=1.15)
    ev = s.on_bar(_bar(1000, 1.05, 1.20, 1.04, 1.10))
    assert ev is not None and ev.kind == "SELL" and "TP" in ev.msg


def test_exit_only_timeout():
    s = ExitOnlyStrategy(_cfg(), "0xT", "T", 1000.0)
    s.pos = OpenPosition(price=1.0, ts=1, sl_px=0.10, max_bars=2)
    assert s.on_bar(_bar(1000, 1.0, 1.01, 0.99, 1.0)) is None
    ev = s.on_bar(_bar(2000, 1.0, 1.01, 0.99, 1.0))
    assert ev is not None and "timeout" in ev.msg


# ═════════ K5: PostPumpStrategy dgn pos tp_px=None TIDAK crash ═════════
def test_postpump_tp_none_guard():
    """REPRO live: B pos (tp_px=None) dipaksa ke PostPump → dulu TypeError,
    sekarang no-crash: SL tetap jalan, TP di-skip."""
    s = PostPumpStrategy(_cfg(), "0xT", "T", 1000.0, mcap_usd=10_000_000.0)
    s.pos = OpenPosition(price=0.03, ts=1, sl_px=0.0255)  # tp_px None (B-style)
    # bar high melewati level TP 'seandainya ada' → tidak crash, tidak exit TP
    ev = s.on_bar(_bar(1000, 0.031, 0.040, 0.030, 0.033))
    assert ev is None  # tidak crash, TP di-skip
    # SL tetap aktif
    ev2 = s.on_bar(_bar(2000, 0.030, 0.030, 0.024, 0.025))
    assert ev2 is not None and ev2.outcome_pct < 0


# ═════════ K6: warm-up replay TIDAK boleh membuat posisi (phantom entry) ═════════
def test_new_strategy_warmed_no_phantom_pos():
    """REPRO: replay bar history (pump→retrace→absorb) membuat entry PostPump
    secara internal → SELL tanpa BUY di journal (2x TP HOME 01/09). Fix: pos
    & tranches di-reset setelah replay; entry hanya dari bar LIVE."""
    from regime.engine import _new_strategy_warmed
    from regime.state import TokenState

    # history yg memicu entry: baseline 1.0 → pump 2.2 → retrace → absorb → reclaim
    bars = []
    ts = 1_000_000
    for i in range(12):
        bars.append([ts + i * 14400, 1.0, 1.01, 0.99, 1.0, 1000.0])
    bars.append([ts + 12 * 14400, 1.05, 2.2, 1.02, 2.0, 1000.0])   # pump
    # absorb 3 bar naik + reclaim → entry di bar ke-4
    for i, c in enumerate([1.9, 1.8, 1.75, 1.72]):
        bars.append([ts + (13 + i) * 14400, c, c * 1.02, c * 0.98, c, 1000.0])

    st = TokenState(token="0xK6", symbol="K6", pool_address="p",
                    mcap_usd=10_000_000.0, bars_4h=bars)
    s = _new_strategy_warmed("C_POSTPUMP", _cfg(), st)
    # replay boleh set baseline/pumped, TAPI tidak boleh entry
    assert s.pos is None, f"replay membuat phantom position! entry={s.pos}"
    if hasattr(s, "tranches"):
        assert s.tranches == []
    # state machine tetap ter-set (pumped) → bar live bisa entry & DIJURNAL
    assert getattr(s, "pumped", False) is True or getattr(s, "absorb", 0) >= 0


def test_new_strategy_warmed_early_tranches_reset():
    """EarlyStrategy juga: replay jangan menyisakan tranche.

    [K128 01/11] default cfg = entry A mati (flag True) → None; logika replay
    EarlyStrategy diuji dengan flag OFF (jalur rollback), plus assert jalur ON.
    """
    import dataclasses
    from regime.engine import _new_strategy_warmed
    from regime.state import TokenState
    bars = []
    ts = 1_000_000
    for i in range(22):
        bars.append([ts + i * 14400, 1.0, 1.01, 0.99, 1.0, 1000.0])
    bars.append([ts + 22 * 14400, 1.05, 2.2, 1.02, 2.0, 1000.0])
    for i, c in enumerate([1.9, 1.8, 1.75, 1.72, 1.70]):
        bars.append([ts + (23 + i) * 14400, c, c * 1.02, c * 0.98, c, 1000.0])
    st = TokenState(token="0xK6b", symbol="K6B", pool_address="p",
                    mcap_usd=1_000_000.0, bars_4h=bars)
    # K128 default: entry A disabled → tidak ada strategy baru
    assert _new_strategy_warmed("A_EARLY", _cfg(), st) is None
    # rollback jalur (flag OFF): replay jangan menyisakan tranche
    cfg_off = dataclasses.replace(_cfg(), a_early_entry_disabled=False)
    s = _new_strategy_warmed("A_EARLY", cfg_off, st)
    assert s.pos is None
    assert s.tranches == []


def test_journal_guard_rejects_sell_without_buy(tmp_path, monkeypatch):
    """K6 guard: SELL tanpa BUY terbuka = ditolak, tidak dijurnal."""
    from regime import engine
    j = tmp_path / "journal.csv"
    monkeypatch.setattr(engine, "JOURNAL", j)
    engine._journal_init()
    ev_sell = engine.Event(kind="SELL", price=1.05, usd=50.0, msg="TP phantom",
                           regime="C_POSTPUMP", outcome_pct=5.0)
    engine._journal_write("0xabc123", "TOK", "C_POSTPUMP", ev_sell, ctx={})
    rows = list(csv.reader(open(j, encoding="utf-8")))
    assert len(rows) == 1  # hanya header — SELL ditolak


def test_journal_guard_allows_buy_then_sell(tmp_path, monkeypatch):
    """BUY dulu baru SELL = valid (counter open posisi)."""
    from regime import engine
    j = tmp_path / "journal.csv"
    monkeypatch.setattr(engine, "JOURNAL", j)
    engine._journal_init()
    ev_buy = engine.Event(kind="BUY", price=1.0, usd=1000.0, msg="entry",
                          regime="C_POSTPUMP")
    ev_sell = engine.Event(kind="SELL", price=1.1, usd=100.0, msg="TP",
                           regime="C_POSTPUMP", outcome_pct=10.0)
    engine._journal_write("0xabc123", "TOK", "C_POSTPUMP", ev_buy, ctx={})
    engine._journal_write("0xabc123", "TOK", "C_POSTPUMP", ev_sell, ctx={})
    rows = list(csv.reader(open(j, encoding="utf-8")))
    assert len(rows) == 3  # header + BUY + SELL


def test_journal_guard_rebuilds_counter_from_existing(tmp_path, monkeypatch):
    """Restart: counter dibangun ulang dari journal lama → SELL posisi restore valid."""
    from regime import engine
    j = tmp_path / "journal.csv"
    with open(j, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ts", "token", "symbol", "regime", "event_kind", "price", "usd",
                    "outcome_pct", "msg", "holders_delta", "lower_high_count",
                    "absorb_bars", "retrace_pct", "vol_ratio", "mcap_usd",
                    "entry_cost_pct", "exit_cost_pct", "bars_to_mfe", "mfe_pct",
                    "executor_regime"])
        w.writerow(["100", "0xabc123", "TOK", "C_POSTPUMP", "BUY", "1.0", "1000",
                    "", "entry", "", "", "", "", "", "", "", "", "", "", ""])
    monkeypatch.setattr(engine, "JOURNAL", j)
    engine._journal_init()
    ev_sell = engine.Event(kind="SELL", price=1.1, usd=100.0, msg="TP",
                           regime="C_POSTPUMP", outcome_pct=10.0)
    engine._journal_write("0xabc123", "TOK", "C_POSTPUMP", ev_sell, ctx={})
    rows = list(csv.reader(open(j, encoding="utf-8")))
    assert len(rows) == 3  # header + BUY lama + SELL baru — tidak ditolak


# ═════════ K7: liquidity gate — tolak entry saat liq < min ═════════
def test_k7_liq_gate_rejects_buy():
    """Token dgn liq < min_liquidity_usd → BUY diubah jadi NOTE SKIP (pure helper)."""
    from regime import engine
    cfg = RegimeConfig()
    buy_ev = engine.Event(kind="BUY", price=0.000005, usd=1000.0, msg="entry",
                          regime="C_POSTPUMP")
    gated = engine._apply_liq_gate(buy_ev, 4_206.0, cfg.min_liquidity_usd)
    assert gated.kind == "NOTE"
    assert "SKIP entry" in gated.msg
    assert "4,206" in gated.msg and "5,000" in gated.msg


def test_k7_liq_gate_allows_healthy_buy():
    """Token sehat (liq >= min) → BUY tetap valid, tidak di-block."""
    from regime import engine
    cfg = RegimeConfig()
    buy_ev = engine.Event(kind="BUY", price=1.0, usd=1000.0, msg="entry",
                          regime="B_MOMENTUM")
    gated = engine._apply_liq_gate(buy_ev, 4_700_000.0, cfg.min_liquidity_usd)
    assert gated.kind == "BUY"  # tidak berubah
    assert gated is buy_ev      # objek sama (tidak dibuat ulang)
    # non-BUY event tidak pernah di-block
    note = engine.Event(kind="NOTE", price=1.0, msg="x", regime="C_POSTPUMP")
    assert engine._apply_liq_gate(note, 0.0, cfg.min_liquidity_usd).kind == "NOTE"


def test_handover_pos_dibawa_ke_exit_only():
    """Simulasi blok engine: regime D→C saat pos B/D terbuka → strategy diganti
    ExitOnly, pos dibawa utuh dgn param asal, entry baru TIDAK bisa."""
    from regime.strategies_bd import MigratedStrategy
    d = MigratedStrategy(_cfg(), "0xT", "T", 1000.0)
    d.pos = OpenPosition(price=0.013124, ts=1, sl_px=0.013124 * 0.8,  # D-style SL -20%
                         trail_pct=0.20, trail_peak=0.013124)
    # handover (logika engine: pos terbuka → ExitOnly)
    assert d.pos is not None
    ex = ExitOnlyStrategy(_cfg(), "0xT", "T", 1000.0)
    ex.pos = d.pos
    ex.regime = "C_POSTPUMP"
    assert ex.pos is d.pos  # posisi diwariskan, bukan disalin
    # entry baru tidak mungkin (ExitOnly tanpa logika entry)
    # SL -20% tetap pakai param asal D, walau regime sekarang C (C MICRO SL -35%)
    ev = ex.on_bar(_bar(1000, 0.013, 0.013, 0.010, 0.011))
    assert ev is not None and ev.outcome_pct == pytest.approx(-20.0)


def test_exit_only_selesai_pos_none():
    """Setelah ExitOnly keluar, pos None → engine reset (strategies[token]=None)
    agar cycle berikutnya bikin strategy fresh."""
    s = ExitOnlyStrategy(_cfg(), "0xT", "T", 1000.0)
    s.pos = OpenPosition(price=1.0, ts=1, sl_px=0.80)
    ev = s.on_bar(_bar(1000, 1.0, 1.0, 0.79, 0.80))
    assert ev is not None and s.pos is None
    # tanpa pos → idle (tidak entry), menunggu di-reset engine
    assert s.on_bar(_bar(2000, 1.0, 1.1, 0.9, 1.05)) is None
