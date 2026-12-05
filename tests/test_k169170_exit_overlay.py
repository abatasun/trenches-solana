# -*- coding: utf-8 -*-
"""K169/K170 (11/11) — SHADOW EXIT OVERLAY lane D: cap lahir-merah & floor trail.
Log-only, nol gate (pola test K167). Kontrak:
  * flag off -> nol tulis (tick & close)
  * non-D regime -> nol tulis
  * K169 redbirth: bars>=2 & MFE<2% -> 1 baris "tick" status redbirth (dedupe)
  * K170 floor_hold: posisi pernah hijau (peak>=entry*1.02) & live px
    menembus trail efektif TAPI masih di atas entry*0,97 -> 1 baris status
    floor_hold dgn hold_px; posisi TAK pernah hijau -> TIDAK pernah hold
  * live px <= entry*0,97 -> nol hold (jalur nyata yang exit, tak ada delta)
  * observe_close -> baris "close" berisi flag redbirth/floor_hold + hold_px,
    state cleared (close kedua -> False)
  * helper overlay_trail_pct: max(trail, 3%) hanya utk posisi hijau
  * fail-open: NaN/None/entry0/live0 -> tanpa raise, tanpa tulis
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime import shadow_exit_overlay as sov  # noqa: E402
from regime.config import RegimeConfig  # noqa: E402


def _cfg(**kw):
    c = RegimeConfig()
    for k, v in kw.items():
        object.__setattr__(c, k, v)
    return c


def _tmp_path():
    p = Path(tempfile.mkdtemp()) / "shadow_exit_overlay.jsonl"
    sov.PATH = p
    return p


def _rows(p):
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def test_flag_off_no_write():
    sov.reset()
    p = _tmp_path()
    c = _cfg(shadow_overlay_d_enabled=False)
    r = sov.observe_tick(c, "0xa", "T", "D_MIGRATED", 0.90, 1.0,
                         trail_pct=0.10, peak_px=1.0, bars=3, mfe_pct=0.0)
    assert r is None and not p.exists()
    sov._SEEN["0xa"] = {"redbirth": True}
    assert sov.observe_close(c, "0xa", "T", "D_MIGRATED", outcome_pct=-8.0) is False
    assert not p.exists()


def test_non_d_regime_ignored():
    sov.reset()
    p = _tmp_path()
    c = _cfg(shadow_overlay_d_enabled=True)
    # lahir-merah sempurna tapi lane B -> nol tulis
    r = sov.observe_tick(c, "0xa", "T", "B_MOMENTUM", 0.90, 1.0,
                         trail_pct=0.10, peak_px=1.0, bars=3, mfe_pct=0.0)
    assert r is None and not p.exists()


def test_redbirth_written_once_dedupe():
    sov.reset()
    p = _tmp_path()
    c = _cfg(shadow_overlay_d_enabled=True)
    r = sov.observe_tick(c, "0xa", "T", "D_MIGRATED", 0.97, 1.0,
                         trail_pct=0.10, peak_px=1.0, bars=2, mfe_pct=1.5,
                         ts=1_700_000_000.0)
    assert r is not None and r["status"] == ["redbirth"]
    rows = _rows(p)
    assert len(rows) == 1 and rows[0]["status"] == "redbirth"
    assert rows[0]["redbirth_cap_pct"] == -5.0
    assert rows[0]["bars"] == 2 and rows[0]["mfe_pct"] == 1.5
    # tick kedua (harga lebih rendah, masih lahir-merah) -> TIDAK tulis lagi
    r2 = sov.observe_tick(c, "0xa", "T", "D_MIGRATED", 0.93, 1.0,
                          trail_pct=0.10, peak_px=1.0, bars=3, mfe_pct=1.5)
    assert r2 is None
    assert len(_rows(p)) == 1


def test_redbirth_not_triggered():
    sov.reset()
    p = _tmp_path()
    c = _cfg(shadow_overlay_d_enabled=True)
    # bars<2 -> belum lahir-merah menurut definisi
    assert sov.observe_tick(c, "0xa", "T", "D_MIGRATED", 0.90, 1.0,
                            trail_pct=0.10, peak_px=1.0, bars=1, mfe_pct=0.0) is None
    # MFE>=2 -> bukan lahir-merah
    assert sov.observe_tick(c, "0xb", "U", "D_MIGRATED", 0.90, 1.0,
                            trail_pct=0.10, peak_px=1.0, bars=3, mfe_pct=2.0) is None
    # MFE None (posisi warisan) -> skip, bukan lahir-merah
    assert sov.observe_tick(c, "0xc", "V", "D_MIGRATED", 0.90, 1.0,
                            trail_pct=0.10, peak_px=1.0, bars=3, mfe_pct=None) is None
    assert not p.exists()


def test_floor_hold_green_position():
    sov.reset()
    p = _tmp_path()
    c = _cfg(shadow_overlay_d_enabled=True)
    # pernah hijau: peak 1.05 vs entry 1.0 (+5% >= +2%); trail 10% → trigger
    # live <= 0.945; live 0.94 masih di atas floor 0.97? TIDAK — 0.94 < 0.97!
    # Pakai live 0.98: menembus 0.945? TIDAK. → perlu peak lebih tinggi.
    # peak 1.10 → trigger live <= 0.99; live 0.98 > floor 0.97 → HOLD.
    r = sov.observe_tick(c, "0xa", "T", "D_MIGRATED", 0.98, 1.0,
                         trail_pct=0.10, peak_px=1.10, bars=4, mfe_pct=10.0,
                         ts=1_700_000_000.0)
    assert r is not None and r["status"] == ["floor_hold"]
    rows = _rows(p)
    assert len(rows) == 1 and rows[0]["status"] == "floor_hold"
    assert rows[0]["floor_px"] == 0.97 and rows[0]["live_px"] == 0.98
    # hold_px tersimpan utk delta close
    assert sov._SEEN["0xa"]["hold_px"] == 0.98
    # dedupe
    r2 = sov.observe_tick(c, "0xa", "T", "D_MIGRATED", 0.975, 1.0,
                          trail_pct=0.10, peak_px=1.10, bars=5, mfe_pct=10.0)
    assert r2 is None
    assert len(_rows(p)) == 1


def test_floor_hold_never_green_no_hold():
    sov.reset()
    p = _tmp_path()
    c = _cfg(shadow_overlay_d_enabled=True)
    # TAK pernah hijau: peak 1.01 (+1% < +2%) — floor BEP tidak aktif walau
    # live menembus trail jauh (lahir-merah tidak digondol floor).
    r = sov.observe_tick(c, "0xa", "T", "D_MIGRATED", 0.90, 1.0,
                         trail_pct=0.10, peak_px=1.01, bars=3, mfe_pct=1.0)
    # posisi ini tetap sah lahir-merah (K169), tapi floor_hold TIDAK boleh ada
    assert r is not None and r["status"] == ["redbirth"]
    rows = _rows(p)
    assert len(rows) == 1 and rows[0]["status"] == "redbirth"
    assert all(x["status"] != "floor_hold" for x in rows)


def test_floor_hold_below_floor_no_hold():
    sov.reset()
    p = _tmp_path()
    c = _cfg(shadow_overlay_d_enabled=True)
    # live sudah di bawah floor 0.97 → bukan hold (exit nyata setara overlay)
    r = sov.observe_tick(c, "0xa", "T", "D_MIGRATED", 0.96, 1.0,
                         trail_pct=0.10, peak_px=1.10, bars=4, mfe_pct=10.0)
    assert r is None and not p.exists()


def test_close_pairs_and_clears():
    sov.reset()
    p = _tmp_path()
    c = _cfg(shadow_overlay_d_enabled=True)
    # posisi redbirth + lalu close exit nyata -12%
    sov.observe_tick(c, "0xa", "T", "D_MIGRATED", 0.97, 1.0,
                     trail_pct=0.10, peak_px=1.0, bars=2, mfe_pct=1.0,
                     ts=1_700_000_000.0)
    ok = sov.observe_close(c, "0xa", "T", "D_MIGRATED",
                           exit_reason="K85 real-time SL", outcome_pct=-12.0,
                           usd=-120.0, mfe_pct=1.0, ts=1_700_000_600.0)
    assert ok is True
    rows = _rows(p)
    assert len(rows) == 2 and rows[1]["event"] == "close"
    assert rows[1]["redbirth"] is True and rows[1]["floor_hold"] is False
    assert rows[1]["outcome_pct"] == -12.0 and rows[1]["hold_px"] is None
    # state cleared → close kedua nol baris
    assert sov.observe_close(c, "0xa", "T", "D_MIGRATED", outcome_pct=-12.0) is False
    assert len(_rows(p)) == 2


def test_close_floor_hold_carries_hold_px():
    sov.reset()
    p = _tmp_path()
    c = _cfg(shadow_overlay_d_enabled=True)
    sov.observe_tick(c, "0xa", "T", "D_MIGRATED", 0.98, 1.0,
                     trail_pct=0.10, peak_px=1.10, bars=4, mfe_pct=10.0)
    assert sov.observe_close(c, "0xa", "T", "D_MIGRATED",
                             exit_reason="K85 real-time trailing",
                             outcome_pct=-6.0, usd=-60.0, mfe_pct=10.0) is True
    rows = _rows(p)
    assert rows[1]["floor_hold"] is True and rows[1]["redbirth"] is False
    assert rows[1]["hold_px"] == 0.98


def test_overlay_trail_pct_helper():
    # posisi hijau: trail efektif = max(trail, 3%)
    assert sov.overlay_trail_pct(0.10, True) == 10.0
    assert sov.overlay_trail_pct(8.0, True) == 8.0
    assert sov.overlay_trail_pct(0.02, True) == 3.0   # 2% < floor 3% → 3%
    # posisi belum hijau: trail apa adanya (tanpa floor)
    assert sov.overlay_trail_pct(0.02, False) == 2.0
    # input tak valid
    assert sov.overlay_trail_pct(None, True) is None
    assert sov.overlay_trail_pct(0.0, True) is None
    assert sov.overlay_trail_pct(-1.0, True) is None


def test_had_green_boundary():
    assert sov.had_green(1.02, 1.0) is True    # tepat +2% → hijau
    assert sov.had_green(1.0199, 1.0) is False
    assert sov.had_green(1.10, 1.0) is True
    assert sov.had_green(None, 1.0) is False
    assert sov.had_green(1.0, 0.0) is False
    assert sov.had_green(float("nan"), 1.0) is False


def test_fail_open_bad_inputs():
    sov.reset()
    p = _tmp_path()
    c = _cfg(shadow_overlay_d_enabled=True)
    assert sov.observe_tick(c, "0xa", "T", "D_MIGRATED", float("nan"), 1.0,
                            trail_pct=0.10, peak_px=1.0, bars=2, mfe_pct=0.0) is None
    assert sov.observe_tick(c, "0xa", "T", "D_MIGRATED", 0.9, 0.0,
                            trail_pct=0.10, peak_px=1.0, bars=2, mfe_pct=0.0) is None
    assert sov.observe_tick(c, "0xa", "T", "D_MIGRATED", None, 1.0,
                            trail_pct=0.10, peak_px=1.0, bars=2, mfe_pct=0.0) is None
    assert sov.observe_tick(c, "0xa", "T", "D_MIGRATED", 0.9, None,
                            trail_pct=0.10, peak_px=1.0, bars=2, mfe_pct=0.0) is None
    assert not p.exists()


def test_config_defaults():
    c = RegimeConfig()
    assert c.shadow_overlay_d_enabled is True
    assert sov.TRAIL_FLOOR_PCT == 3.0
    assert sov.GREEN_GATE_PCT == 2.0
    assert sov.REDBIRTH_MFE_PCT == 2.0
    assert sov.REDBIRTH_CAP_PCT == -5.0
