"""Tes deterministik untuk tools/entry_cost_ab_replay.py (path-sama A/B, OOS).

Fixture murni (tanpa state/jurnal live) — mengunci SEMANTIK envelope exit supaya
replay tidak diam-diam beda dari base.ExitOnlyStrategy.on_bar.
"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import entry_cost_ab_replay as R  # noqa: E402

# bar = [ts, open, high, low, close, vol]
def bar(h, l, c, o=None, ts=0):
    return [ts, o if o is not None else h, h, l, c, 0.0]


def test_trail_close_based_exit():
    """peak 1.5x -> trail 15% = 1.275; close 1.00 < 1.275 => exit di close (0.0%)."""
    bars = [bar(1.5, 1.4, 1.5), bar(1.5, 1.0, 1.0)]
    assert R.sim_exit(bars, 1.0, tp=None) == pytest.approx(0.0, abs=1e-9)


def test_trail_precedes_tp_on_same_bar():
    """Bar yg high-nya >= TP tapi close-nya di bawah trail => TRAIL menang (bukan +40)."""
    bars = [bar(1.45, 1.05, 1.10)]
    assert R.sim_exit(bars, 1.0, tp=40.0) == pytest.approx(10.0, abs=1e-9)


def test_tp_hit():
    bars = [bar(1.45, 1.40, 1.45)]
    assert R.sim_exit(bars, 1.0, tp=40.0) == pytest.approx(40.0, abs=1e-9)


def test_k50_cutloss_early():
    """bar1 MFE 2% (<10%), bar2 low 0.85 <= entry*0.88 => cut -12%."""
    bars = [bar(1.02, 0.99, 1.00), bar(1.00, 0.85, 0.87)]
    assert R.sim_exit(bars, 1.0, cut_pct=12.0, cut_bars=2, cut_mfe=10.0) == pytest.approx(-12.0, abs=1e-9)


def test_k50_not_fired_when_mfe_reached():
    """MFE >= 10% => cut tidak boleh aktif; exit lewat trailing (close) saja."""
    bars = [bar(1.15, 1.05, 1.12), bar(1.10, 0.90, 0.92)]
    out = R.sim_exit(bars, 1.0, cut_pct=12.0, cut_bars=2, cut_mfe=10.0, trail=15.0)
    # peak 1.15 -> trail 0.9775; close 0.92 < 0.9775 => exit di 0.92 => -8%
    assert out == pytest.approx(-8.0, abs=1e-9)


def test_sl_hit():
    bars = [bar(1.0, 0.79, 0.80)]
    # peak 1.0 -> trail 0.85, close 0.80 < 0.85 => trailing lebih dulu, bukan SL
    assert R.sim_exit(bars, 1.0, trail=None, sl=-20.0) == pytest.approx(-20.0, abs=1e-9)


def test_partial_tp_half_at_level_then_trail_remainder():
    """B: 50% di +20% (=+10 kontribusi) lalu sisa kena trail di close 1.00 (=0) => 10.0%."""
    bars = [bar(1.25, 1.20, 1.25), bar(1.30, 1.00, 1.00)]
    a = R.sim_exit(bars, 1.0, trail=15.0, pt=None)
    b = R.sim_exit(bars, 1.0, trail=15.0, pt=20.0, frac=0.5)
    assert a == pytest.approx(0.0, abs=1e-9)      # A: peak 1.30 -> trail 1.105; close 1.00 < 1.105 => 0%
    assert b == pytest.approx(10.0 + 0.5 * 0.0, abs=1e-9)


def test_partial_tp_worse_when_runner_hits_tp():
    """Path lurus ke TP+40: A=40, B=0.5*20+0.5*40=30 => partial kalah di trend kuat."""
    bars = [bar(1.25, 1.20, 1.25), bar(1.45, 1.41, 1.45)]
    a = R.sim_exit(bars, 1.0, trail=15.0, tp=40.0, pt=None)
    b = R.sim_exit(bars, 1.0, trail=15.0, tp=40.0, pt=20.0, frac=0.5)
    assert a == pytest.approx(40.0, abs=1e-9)
    assert b == pytest.approx(30.0, abs=1e-9)


def test_partial_tp_better_when_give_back():
    """Path naik +25% lalu rontok: A < 0, B mengunci +10 dari separuh posisi."""
    bars = [bar(1.25, 1.20, 1.25), bar(1.20, 0.95, 0.96)]
    a = R.sim_exit(bars, 1.0, trail=15.0, pt=None)
    b = R.sim_exit(bars, 1.0, trail=15.0, pt=20.0, frac=0.5)
    assert a == pytest.approx(-4.0, abs=1e-9)                      # peak 1.25 -> trail 1.0625; close 0.96
    assert b == pytest.approx(10.0 + 0.5 * (-4.0), abs=1e-9)       # = +8.0


def test_max_bars_timeout():
    bars = [bar(1.02, 0.99, 1.00) for _ in range(4)]
    assert R.sim_exit(bars, 1.0, trail=None, sl=None, tp=None, cut_pct=0.0,
                      max_bars=3) == pytest.approx(0.0, abs=1e-9)


def test_block_stats_and_wr_pf():
    g = [{"a": 2.0}, {"a": -1.0}, {"a": 1.0}, {"a": -0.5}]
    b = R.block(g, "a")
    assert b["n"] == 4
    assert b["s"] == pytest.approx(15.0)          # Σ per $1000 = 1.5*10
    assert b["wr"] == pytest.approx(50.0)
    assert b["pf"] == pytest.approx(30.0 / 15.0)  # (20+10)/(10+5)
    assert R.block([{"a": -1.0}], "a")["pf"] == 0.0


def test_sign_test_symmetry():
    assert R.sign_test(0, 0) == 1.0
    assert R.sign_test(9, 0) == pytest.approx(1 / 2 ** 9)
    assert R.sign_test(1, 1) == pytest.approx(0.75)


def test_filter_end_to_end_on_fixture(tmp_path, capsys):
    """rule_filter: T memisahkan KEEP/DROP deterministik dari ec."""
    pairs = [
        dict(w="Sep", regime="D_MIGRATED", token="a", nb=3, ec=1.0, tag="lain", held=100, actual=3.0, ep=1.0, bars=[]),
        dict(w="Sep", regime="D_MIGRATED", token="b", nb=3, ec=6.0, tag="lain", held=100, actual=-5.0, ep=1.0, bars=[]),
        dict(w="Okt", regime="D_MIGRATED", token="c", nb=3, ec=1.2, tag="lain", held=100, actual=2.0, ep=1.0, bars=[]),
        dict(w="Okt", regime="D_MIGRATED", token="d", nb=3, ec=8.0, tag="lain", held=100, actual=-4.0, ep=1.0, bars=[]),
    ]
    rows = R.rule_filter(pairs, [2.5])
    out = capsys.readouterr().out
    assert rows[0]["sep"]["n"] == 1 and rows[0]["sep"]["s"] == pytest.approx(30.0)
    assert rows[0]["okt"]["n"] == 1 and rows[0]["okt"]["s"] == pytest.approx(20.0)
    assert rows[0]["drop"]["n"] == 2 and rows[0]["drop"]["s"] == pytest.approx(-90.0)
    assert "pilih di in-sample" in out


def test_build_pairs_lifo_and_sidecar(tmp_path):
    """BUY/SELL LIFO per token[:16] + state bar window (causal)."""
    tok = "0xabc1234567890abc"
    st = tmp_path / "state"
    st.mkdir()
    (st / (tok + ".json")).write_text(
        __import__("json").dumps({"bars_4h": [[100, 1.0, 1.05, 0.98, 1.0, 0],
                                             [200, 1.0, 1.5, 0.95, 1.4, 0],
                                             [300, 1.4, 1.6, 1.3, 1.5, 0]]}),
        encoding="utf-8")
    jr = tmp_path / "j.csv"
    jr.write_text(
        "ts,token,event_kind,price,usd,outcome_pct,msg,regime,entry_cost_pct\n"
        f"100,{tok},BUY,1.0,1000,,entry,D_MIGRATED,2.0\n"
        f"290,{tok},SELL,1.5,500,50.0,TP (exit-only),D_MIGRATED,2.0\n",
        encoding="utf-8")
    pairs, skip = R.build(str(jr), str(st / "*.json"), 0)
    assert len(pairs) == 1
    p = pairs[0]
    assert p["ec"] == pytest.approx(2.0)
    assert p["nb"] == 3                      # 100..290+ (window ke st+4h -> bar 300 masuk)
    assert p["w"] == "Okt"                   # split_ts=0 -> semua >= split
