"""Tests journal cost + MFE tracking (kajian @magersih O2/O6 — regime bot saja).

Isolasi total: JOURNAL dipatch ke tmp_path, tanpa sentuh journal live.
"""
import sys
import csv
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from regime.base import OpenPosition, RegimeStrategy
from regime.strategies_v2 import PostPumpStrategy
from regime.strategies_bd import MomentumStrategy
from regime.config import RegimeConfig
from regime.state import Bar4H
from regime import engine


def _bar(ts, o, h, l, c, v=1000.0):
    return Bar4H(ts, o, h, l, c, v)


# ═════════ estimate_cost_pct ═════════
def test_estimate_cost_basic():
    # $1.000 di pool $100k → impact 1% + fee 0.3%
    assert abs(engine.estimate_cost_pct(1000.0, 100_000.0) - 1.3) < 1e-9


def test_estimate_cost_no_liquidity():
    # liq tidak diketahui → fee saja (bukan crash, bukan asumsi liar)
    assert engine.estimate_cost_pct(1000.0, None) == 0.3
    assert engine.estimate_cost_pct(1000.0, 0) == 0.3


def test_estimate_cost_thin_pool():
    # pool tipis $5k, size $1k → impact 20% — justru pelajaran O2
    assert abs(engine.estimate_cost_pct(1000.0, 5_000.0) - 20.3) < 1e-9


# ═════════ MFE tracking ═════════
class _ExitOnly(RegimeStrategy):
    regime = "TEST"

    def on_bar(self, bar):
        if self.pos:
            e = self.pos
            e.bars += 1
            self._update_mfe(bar)
            if e.bars >= 4:
                return self._exit(bar, bar.close, "test exit")
        return None


def test_mfe_tracking_and_exit_ctx():
    s = _ExitOnly(RegimeConfig(), "0xT", "T", 1000.0)
    s.pos = OpenPosition(price=1.0, ts=1, sl_px=0.5)
    ev = None
    # bar1 high 1.05, bar2 high 1.20 (MFE), bar3 high 1.10, bar4 exit
    for i, (h, c) in enumerate([(1.05, 1.02), (1.20, 1.10), (1.10, 1.05), (1.06, 1.04)]):
        ev = s.on_bar(_bar(1000 + i * 100, c, h, c * 0.99, c))
    assert ev is not None and ev.kind == "SELL"
    assert ev.ctx["mfe_pct"] == 20.0       # peak high vs entry
    assert ev.ctx["bars_to_mfe"] == 2      # bar ke-2 (bars sudah di-increment)


def test_postpump_mfe_flow():
    s = PostPumpStrategy(RegimeConfig(), "0xT", "T", 1000.0, mcap_usd=200_000_000.0)
    # build baseline & pump (MAJOR: pump 30%, retrace 15%, TP 15%)
    for i in range(12):
        s.on_bar(_bar(i * 100, 1.0, 1.01, 0.99, 1.0))
    s.on_bar(_bar(10_000, 1.1, 1.5, 1.05, 1.45))          # pump
    ev = None
    # retrace 15%+ → absorb 3 bar naik → entry bar ke-4
    for i, c in enumerate([1.22, 1.23, 1.24, 1.25]):
        ev = s.on_bar(_bar(20_000 + i * 100, c, c * 1.005, c * 0.99, c))
    assert s.pos is not None, "harus entry POSTPUMP"
    entry_px = s.pos.price
    # naik → TP 40% (K30: c_tp_keep)
    tp_px = entry_px * 1.40
    ev = s.on_bar(_bar(30_000, tp_px, tp_px, tp_px * 0.995, tp_px))
    assert ev is not None and ev.kind == "SELL"
    assert ev.ctx["mfe_pct"] >= 15.0
    assert ev.ctx["bars_to_mfe"] >= 1


def test_entry_cost_set_on_pos():
    """Engine-set cost tersimpan di pos → _exit membawanya ke ctx."""
    s = _ExitOnly(RegimeConfig(), "0xT", "T", 1000.0)
    s.pos = OpenPosition(price=1.0, ts=1, sl_px=0.5)
    s.pos.entry_cost_pct = 1.3
    ev = s.on_bar(_bar(1000, 1.05, 1.06, 1.04, 1.05))
    ev = s.on_bar(_bar(1100, 1.05, 1.06, 1.04, 1.05))
    ev = s.on_bar(_bar(1200, 1.05, 1.06, 1.04, 1.05))
    ev = s.on_bar(_bar(1300, 1.05, 1.06, 1.04, 1.05))
    assert ev.ctx["entry_cost_pct"] == 1.3


# ═════════ journal migration ═════════
def test_journal_init_migrates_old_header(tmp_path, monkeypatch):
    j = tmp_path / "journal.csv"
    old_cols = ["ts", "token", "symbol", "regime", "event_kind", "price", "usd",
                "outcome_pct", "msg", "holders_delta", "lower_high_count",
                "absorb_bars", "retrace_pct", "vol_ratio", "mcap_usd"]
    with open(j, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow(old_cols)
        csv.writer(f).writerow(["123", "0xabc", "TOK", "C_POSTPUMP", "BUY",
                                "0.1", "1000", "", "x", "", "", "", "", "", ""])
    monkeypatch.setattr(engine, "JOURNAL", j)
    engine._journal_init()
    rows = list(csv.reader(open(j, encoding="utf-8")))
    # C3+K99+K104: kolom aditif di UJUNG; blok cost/MFE tidak bergeser
    assert rows[0][-14:-6] == list(engine.ONCHAIN_COLS)
    assert rows[0][-6:-3] == list(engine.EXIT_META_COLS)
    assert rows[0][-3:] == list(engine.EXIT_LATENCY_COLS)
    assert rows[0][-22:-18] == ["entry_cost_pct", "exit_cost_pct", "bars_to_mfe", "mfe_pct"]
    assert len(rows[1]) == len(rows[0])   # baris lama di-pad
    assert rows[1][2] == "TOK"            # data lama utuh


def test_journal_write_new_columns(tmp_path, monkeypatch):
    j = tmp_path / "journal.csv"
    monkeypatch.setattr(engine, "JOURNAL", j)
    ev_buy = engine.Event(kind="BUY", price=1.0, usd=1000.0, msg="entry",
                          regime="C_POSTPUMP")
    ev = engine.Event(kind="SELL", price=1.05, usd=50.0, msg="TP", regime="C_POSTPUMP",
                      outcome_pct=5.0, ctx={"exit_cost_pct": 1.2, "bars_to_mfe": 2,
                                            "mfe_pct": 15.0})
    engine._journal_write("0xabc123", "TOK", "C_POSTPUMP", ev_buy, ctx={})
    engine._journal_write("0xabc123", "TOK", "C_POSTPUMP", ev, ctx=ev.ctx)
    rows = list(csv.reader(open(j, encoding="utf-8")))
    assert rows[0][-14:-6] == list(engine.ONCHAIN_COLS)
    # blok lama tidak bergeser: cost(4) + executor(1) + exit(3) = indeks -17..-9
    assert rows[2][-22:-14] == ["", "1.2", "2", "15.0", "C_POSTPUMP", "", "", ""]
    assert rows[2][-14:-6] == [""] * 8
    # K99: baris SELL punya label mesin (dulu hanya string manusia di msg)
    assert rows[2][-5] == "TP"
    assert rows[1][-4] == ""              # BUY: exit_reason kosong
    # K163: kolom latency kosong utk bar-exit (jujur kosong)
    assert rows[2][-3:] == ["", "", ""]
