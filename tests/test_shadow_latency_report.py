# -*- coding: utf-8 -*-
"""Tes tool D1 report (read-only). Dua bug 2026-10-11:

(1) liveness(): angka "sweep/hari" dihitung dari SEMUA BARIS (posisi x sweep) ->
    tampil 4.511/hari padahal sweep unik ~244/hari (target cron */5 = 288).
(2) tabel counterfactual hanya membaca `cut_breach_pct`; live-check praktis selalu
    menembak di `trail` -> 3/18 close yang punya sampel sah dibuang, tabel kosong.
"""
import datetime as dt
import importlib.util
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "tools", "shadow_latency_report.py")


def _load(monkeypatch=None, env=None):
    if env and monkeypatch:
        for k, v in env.items():
            monkeypatch.setenv(k, str(v))
    spec = importlib.util.spec_from_file_location("slr_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_liveness_bedakan_sweep_unik_dan_baris():
    m = _load()
    now = 1_800_000_000.0
    probes = [{"ts": now - 600, "event": "probe"},
              {"ts": now - 600, "event": "probe"},
              {"ts": now - 300, "event": "probe"}]
    lv = m.liveness(probes, now=now)
    assert lv["n_rows"] == 3
    assert lv["n_sweeps"] == 2
    day = dt.datetime.fromtimestamp(now - 600).strftime("%Y-%m-%d")
    assert lv["per_day"][day] == 2          # sweep unik
    assert lv["per_day_rows"][day] == 3     # baris (2 posisi di sweep sama)


def test_breach_of_fallback_trail_dan_priority():
    m = _load()
    c = {"fill_pct": -13.13, "trail_breach_pct": -13.726,
         "trail_delta_pp": 0.6, "trail_latency_min": 55.3}
    assert m.breach_of(c) == ("trail", -13.726, 0.6, 55.3)
    assert m.breach_of({"cut_breach_pct": None, "sl_breach_pct": None}) is None
    c3 = {"cut_breach_pct": -12.0, "cut_delta_pp": -1.0, "trail_breach_pct": -9.0}
    assert m.breach_of(c3)[0] == "cut"      # priority cut > trail


def test_main_menampilkan_close_trail_only(tmp_path, monkeypatch, capsys):
    probe = tmp_path / "probe.jsonl"
    rows = [
        {"ts": 1791724504.0, "event": "probe", "dev_pp": 0.3},
        {"ts": 1791724804.0, "event": "close", "token16": "0xabc", "lane": "main",
         "sym": "CASHED", "tag": "trailing 15% dari peak", "fill_pct": -13.13,
         "exit_ts": 1791724700.0, "suspect": 0,
         "trail_breach_pct": -13.726, "trail_delta_pp": 0.6, "trail_latency_min": 55.3},
    ]
    probe.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    m = _load(monkeypatch, env={
        "SHADOW_PROBE_PATH": str(probe),
        "SHADOW_JOURNAL": str(tmp_path / "tidak_ada.csv"),
        "SHADOW_CORRECTIONS": str(tmp_path / "tidak_ada_corr.csv"),
    })
    rc = m.main([])
    out = capsys.readouterr().out
    assert rc in (0, 2)
    assert "trailing 15% dari peak" in out   # tag utuh (kolom 24 char)
    assert "trail" in out and "-13.7" in out   # breach trail ikut masuk tabel
    assert " trail " in out                  # kolom breach-key
    assert "-13.7" in out                    # breach masuk tabel (dulu kosong)
    assert "1/1 close TANPA breach" not in out
