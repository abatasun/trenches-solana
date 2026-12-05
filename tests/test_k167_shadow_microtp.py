# -*- coding: utf-8 -*-
"""K167 (11/11) — SHADOW-MICRO-TP: deteksi momen kecil (+2%) di jalur live K85.
Log-only, nol gate (pola K139). Kontrak:
  * flag off -> nol tulis; flag on -> 1 baris "hit" saat live_px menyentuh
    entry_px*(1+threshold), dedupe per posisi (token16)
  * observe_close saat SELL -> baris "close" pasangan (outcome final);
    token tak pernah hit -> nol baris close
  * threshold dari cfg.shadow_microtp_threshold_pct (default 2.0)
  * fail-open: state rusak/live_px NaN/entry 0 -> return False tanpa raise
  * dedupe state reset() utk test
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime import shadow_microtp as sm  # noqa: E402
from regime.config import RegimeConfig  # noqa: E402


def _cfg(**kw):
    c = RegimeConfig()
    for k, v in kw.items():
        object.__setattr__(c, k, v)
    return c


def _tmp_path():
    p = Path(tempfile.mkdtemp()) / "shadow_microtp.jsonl"
    sm.PATH = p
    return p


def _rows(p):
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def test_flag_off_no_write():
    sm.reset()
    p = _tmp_path()
    c = _cfg(shadow_microtp_enabled=False)
    r = sm.observe_tick(c, "0xa", "T", "B_MOMENTUM", 2.0, 1.0)
    assert r is False and not p.exists()
    # close flag off juga nol
    sm._SEEN["0xa"] = {"hit_ts": 1.0, "entry_px": 1.0, "level_px": 1.02}
    r2 = sm.observe_close(c, "0xa", "T", "B_MOMENTUM", outcome_pct=-5.0)
    assert r2 is False and not p.exists()


def test_hit_below_level_no_write():
    sm.reset()
    p = _tmp_path()
    c = _cfg(shadow_microtp_enabled=True, shadow_microtp_threshold_pct=2.0)
    r = sm.observe_tick(c, "0xa", "T", "B_MOMENTUM", 1.01, 1.0)  # +1% < +2%
    assert r is False and not p.exists()


def test_hit_writes_one_row_dedupe():
    sm.reset()
    p = _tmp_path()
    c = _cfg(shadow_microtp_enabled=True, shadow_microtp_threshold_pct=2.0)
    r1 = sm.observe_tick(c, "0xa", "T", "B_MOMENTUM", 1.05, 1.0, ts=1_700_000_000.0)
    assert r1 is True
    rows = _rows(p)
    assert len(rows) == 1 and rows[0]["token16"] == "0xa"
    assert rows[0]["threshold_pct"] == 2.0
    assert rows[0]["gain_at_hit_pct"] == 5.0
    assert rows[0]["level_px"] == 1.02
    # tick kedua dgn harga lebih tinggi -> TIDAK menulis lagi (dedupe)
    r2 = sm.observe_tick(c, "0xa", "T", "B_MOMENTUM", 1.10, 1.0)
    assert r2 is True
    assert len(_rows(p)) == 1


def test_close_pairs_and_clears_state():
    sm.reset()
    p = _tmp_path()
    c = _cfg(shadow_microtp_enabled=True, shadow_microtp_threshold_pct=2.0)
    assert sm.observe_tick(c, "0xb", "U", "D_MIGRATED", 1.03, 1.0, ts=1_700_000_000.0)
    assert sm.observe_close(c, "0xb", "U", "D_MIGRATED", exit_reason="TRAIL_LIVE",
                            outcome_pct=-4.2, usd=-42.0, mfe_pct=3.0,
                            ts=1_700_000_360.0)
    rows = _rows(p)
    assert len(rows) == 2 and rows[1]["event"] == "close"
    assert rows[1]["outcome_pct"] == -4.2 and rows[1]["mfe_pct"] == 3.0
    assert rows[1]["hit_ts"] == 1_700_000_000.0
    # state cleared: close kedua -> nol baris
    assert sm.observe_close(c, "0xb", "U", "D_MIGRATED", outcome_pct=-4.2) is False
    assert len(_rows(p)) == 2


def test_close_without_hit_no_row():
    sm.reset()
    p = _tmp_path()
    c = _cfg(shadow_microtp_enabled=True)
    assert sm.observe_close(c, "0xc", "V", "C_POSTPUMP", outcome_pct=+9.0) is False
    assert not p.exists()


def test_fail_open_bad_inputs():
    sm.reset()
    p = _tmp_path()
    c = _cfg(shadow_microtp_enabled=True)
    assert sm.observe_tick(c, "0xd", "W", "DEAD", float("nan"), 1.0) is False
    assert sm.observe_tick(c, "0xd", "W", "DEAD", 2.0, 0.0) is False  # entry 0
    assert sm.observe_tick(c, "0xd", "W", "DEAD", 2.0, None) is False
    assert sm.observe_tick(c, "0xd", "W", "DEAD", None, 1.0) is False
    assert not p.exists()


def test_threshold_from_cfg():
    sm.reset()
    p = _tmp_path()
    c = _cfg(shadow_microtp_enabled=True, shadow_microtp_threshold_pct=3.0)
    # +2.5% < level 3% -> nol tulis
    assert sm.observe_tick(c, "0xe", "X", "B_MOMENTUM", 1.025, 1.0) is False
    # +3.5% >= level -> tulis
    assert sm.observe_tick(c, "0xe", "X", "B_MOMENTUM", 1.035, 1.0)
    rows = _rows(p)
    assert len(rows) == 1 and rows[0]["threshold_pct"] == 3.0
