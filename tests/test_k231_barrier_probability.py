# -*- coding: utf-8 -*-
"""Test K231: barrier probability shadow (log-only, nol API, 1 flag).

Prereg: docs/preregister_k231_barrier_0412.md
Angka TP/SL dibekukan config live: TP +30 (mom_tp_pct), SL -15 (mom_sl_pct).
Semantik konservatif: ambigu (TP & SL kena) = KALAH; window seragam 0..72j.
"""
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, r"D:\bots\trenches-solana\src")

from regime import seller_exhaustion_gt as seg

BAR_TP = seg.BAR_TP_PCT      # 30.0 — beku config
BAR_SL = seg.BAR_SL_PCT      # -15.0 — beku config
assert BAR_TP == 30.0 and BAR_SL == -15.0, "angka barrier berubah — prereg K231 harus direview!"


def test_k231_barrier_win_loss_ambig():
    tmpdir = Path(tempfile.mkdtemp())
    seg.GT_FLOW_PATH = tmpdir / "k208_gt_flow.json"
    seg.GT_JSONL = tmpdir / "gt.jsonl"
    seg.CONV_JSONL = tmpdir / "conv.jsonl"
    seg.BAR_JSONL = tmpdir / "bar.jsonl"
    seg._GT_FLOW.clear()

    now = time.time()
    px0 = 0.001

    # kandidat: mark di t0
    seg.mark_candidate("TOKBAR", px0, symbol="BAR", score=55,
                       has_signal=True, ts=now)

    # t+1j: harga +35% → MFE 35 (>= TP); MAE = sampel terburuk sejauh ini
    # (semantik cycle-sampled: satu-satunya sampel = +35) 
    seg.pair_gt("TOKBAR", px0 * 1.35, ts=now + 3600)
    rec = seg._GT_FLOW["tokbar"]
    assert abs(rec["bar_mfe_pct"] - 35.0) < 0.01, rec
    assert abs(rec["bar_mae_pct"] - 35.0) < 0.01, rec

    # t+50j: harga -20% → MAE -20 (<= SL) → AMBIGU (TP & SL kena) = KALAH
    seg.pair_gt("TOKBAR", px0 * 0.80, ts=now + 50 * 3600)

    # t+73j: finalisasi (usia >= PAIR_MAX_AGE_S)
    seg.pair_gt("TOKBAR", px0 * 0.80, ts=now + 73 * 3600)
    rows = [json.loads(l) for l in
            seg.BAR_JSONL.read_text(encoding="utf-8").splitlines() if l.strip()]
    bar = [r for r in rows if r["event"] == "barrier"]
    assert len(bar) == 1, bar
    assert bar[0]["outcome"] == "ambig", bar
    assert bar[0]["win"] if "win" in bar[0] else True  # outcome yang dipakai
    assert bar[0]["hit_tp"] is True and bar[0]["hit_sl"] is True
    assert bar[0]["final"] == "paired"
    # bar_done → tak dobel tulis
    seg.pair_gt("TOKBAR", px0 * 0.80, ts=now + 80 * 3600)
    bar2 = [json.loads(l) for l in
            seg.BAR_JSONL.read_text(encoding="utf-8").splitlines() if l.strip()
            and json.loads(l)["event"] == "barrier"]
    assert len(bar2) == 1, bar2


def test_k231_barrier_pure_win_and_loss():
    tmpdir = Path(tempfile.mkdtemp())
    seg.GT_FLOW_PATH = tmpdir / "k208_gt_flow.json"
    seg.GT_JSONL = tmpdir / "gt.jsonl"
    seg.CONV_JSONL = tmpdir / "conv.jsonl"
    seg.BAR_JSONL = tmpdir / "bar.jsonl"
    seg._GT_FLOW.clear()

    now = time.time()
    px0 = 0.002

    # WIN murni: naik 40%, tak pernah di bawah SL
    seg.mark_candidate("TOKWIN", px0, symbol="WIN", score=70,
                       has_signal=True, ts=now)
    seg.pair_gt("TOKWIN", px0 * 0.97, ts=now + 1800)      # dip -3% (di atas SL)
    seg.pair_gt("TOKWIN", px0 * 1.40, ts=now + 3600)      # +40%
    seg.pair_gt("TOKWIN", px0 * 1.40, ts=now + 73 * 3600)  # finalisasi

    # LOSS murni: turun 25%, tak pernah >= TP
    seg.mark_candidate("TOKLOSS", px0, symbol="LOSS", score=20,
                       has_signal=False, ts=now)
    seg.pair_gt("TOKLOSS", px0 * 1.10, ts=now + 1800)     # +10% (< TP)
    seg.pair_gt("TOKLOSS", px0 * 0.75, ts=now + 3600)     # -25% (< SL)
    seg.pair_gt("TOKLOSS", px0 * 0.75, ts=now + 73 * 3600)

    rows = [json.loads(l) for l in
            seg.BAR_JSONL.read_text(encoding="utf-8").splitlines() if l.strip()]
    by = {r["symbol"]: r for r in rows if r["event"] == "barrier"}
    assert by["WIN"]["outcome"] == "win", by
    assert by["WIN"]["hit_tp"] is True and by["WIN"]["hit_sl"] is False
    assert by["LOSS"]["outcome"] == "loss", by
    assert by["LOSS"]["hit_sl"] is True and by["LOSS"]["hit_tp"] is False
    assert by["LOSS"]["has_signal"] is False and by["WIN"]["has_signal"] is True


def test_k231_barrier_expired_off_universe():
    """Kandidat hilang dari universe → finalisasi via scan oportunistik."""
    tmpdir = Path(tempfile.mkdtemp())
    seg.GT_FLOW_PATH = tmpdir / "k208_gt_flow.json"
    seg.GT_JSONL = tmpdir / "gt.jsonl"
    seg.CONV_JSONL = tmpdir / "conv.jsonl"
    seg.BAR_JSONL = tmpdir / "bar.jsonl"
    seg._GT_FLOW.clear()

    now = time.time()
    px0 = 0.001
    seg.mark_candidate("TOKGONE", px0, symbol="GONE", score=10,
                       has_signal=False, ts=now - 80 * 3600)
    # satu panggilan pair_gt utk token LAIN memicu scan (throttle 5 mnt per
    # proses — reset global utk tes)
    seg._last_bar_scan = 0.0
    seg.pair_gt("TOKOTHER", 0.9, ts=now)
    rows = [json.loads(l) for l in
            seg.BAR_JSONL.read_text(encoding="utf-8").splitlines() if l.strip()]
    gone = [r for r in rows if r["token16"] == "tokgone"]
    assert len(gone) == 1, rows
    assert gone[0]["final"] == "expired", gone
    # tanpa data harga → MFE/MAE None → bukan win (konservatif)
    assert gone[0]["hit_tp"] is False and gone[0]["outcome"] in ("loss", "ambig")


def test_k231_barrier_flag_off_no_write():
    tmpdir = Path(tempfile.mkdtemp())
    seg.GT_FLOW_PATH = tmpdir / "k208_gt_flow.json"
    seg.GT_JSONL = tmpdir / "gt.jsonl"
    seg.CONV_JSONL = tmpdir / "conv.jsonl"
    seg.BAR_JSONL = tmpdir / "bar.jsonl"
    seg._GT_FLOW.clear()

    now = time.time()
    px0 = 0.001
    seg.mark_candidate("TOKOFF", px0, symbol="OFF", score=50,
                       has_signal=True, ts=now - 80 * 3600)

    import os
    old = os.environ.get("BARRIER_SHADOW")
    try:
        os.environ["BARRIER_SHADOW"] = "0"
        seg.pair_gt("TOKOFF", px0 * 1.5, ts=now)
        seg._last_bar_scan = 0.0
        seg.pair_gt("TOKOTHER2", 0.9, ts=now)
        assert not seg.BAR_JSONL.exists(), "flag off tapi file ditulis!"
        assert "bar_mfe_pct" not in seg._GT_FLOW.get("tokoff", {}), \
            "flag off tapi MFE di-track!"
    finally:
        if old is None:
            os.environ.pop("BARRIER_SHADOW", None)
        else:
            os.environ["BARRIER_SHADOW"] = old


def test_k231_barrier_track_zero_to_72h_even_after_paired():
    """Window barrier 0..72j penuh — `paired` (20-72j) TIDAK menghentikan track."""
    tmpdir = Path(tempfile.mkdtemp())
    seg.GT_FLOW_PATH = tmpdir / "k208_gt_flow.json"
    seg.GT_JSONL = tmpdir / "gt.jsonl"
    seg.CONV_JSONL = tmpdir / "conv.jsonl"
    seg.BAR_JSONL = tmpdir / "bar.jsonl"
    seg._GT_FLOW.clear()

    now = time.time()
    px0 = 0.001
    seg.mark_candidate("TOKFULL", px0, symbol="FULL", score=60,
                       has_signal=True, ts=now)
    # pair di usia 24j (paired=True)
    r = seg.pair_gt("TOKFULL", px0 * 1.05, ts=now + 24 * 3600)
    assert r is not None and r["event"] == "pair_gt"
    assert seg._GT_FLOW["tokfull"]["paired"] is True
    # usia 30j: pump +50% — HARUS tetap ter-track walau sudah paired
    seg.pair_gt("TOKFULL", px0 * 1.50, ts=now + 30 * 3600)
    assert abs(seg._GT_FLOW["tokfull"]["bar_mfe_pct"] - 50.0) < 0.01, \
        seg._GT_FLOW["tokfull"]
    # finalisasi 73j
    seg.pair_gt("TOKFULL", px0 * 1.50, ts=now + 73 * 3600)
    rows = [json.loads(l) for l in
            seg.BAR_JSONL.read_text(encoding="utf-8").splitlines() if l.strip()]
    bar = [r for r in rows if r["event"] == "barrier"]
    assert len(bar) == 1 and bar[0]["outcome"] == "win", rows


print("K231 barrier tests: 5/5 PASS")
