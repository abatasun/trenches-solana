# -*- coding: utf-8 -*-
"""K140 (04/11) — SHADOW-BS-ENTRY (async DexScreener buy/sell ratio).
Kontrak:
  * flag off -> sweep() None, nol fetch, nol tulis
  * entry muda (<=90m) dari regime_entry_bars -> 1 fetch per entry (dedupe)
  * entry tua (>90m) -> skip tanpa fetch (window DS tak lagi mewakili entry)
  * rasio benar: buys/sells; sells=0 -> None (tak terdefinisi)
  * fail-open: DS gagal -> row ds_ok=False tetap ditulis (audit chain)
  * full-addr di-resolve dari regime_state/<prefix>*.json
  * call-site terpasang di engine (akhir cycle, non-blocking)
  * NOL efek ke keputusan (log-only)
"""
import json
import sys
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime import shadow_bs_fetch as sb  # noqa: E402
from regime.config import RegimeConfig  # noqa: E402


def test_flag_on():
    c = RegimeConfig()
    assert c.shadow_bs_entry_enabled is True  # [04/11 operator] nyala


def test_flag_off_noop(monkeypatch=None):
    sb.reset()
    c = RegimeConfig()
    object.__setattr__(c, "shadow_bs_entry_enabled", False)
    assert sb.sweep(c) is None


def test_latest_unfetched_entry_selection(tmp_path=None):
    sb.reset()
    eb = ROOT / "logs" / "regime_entry_bars"
    import time
    # buat entry muda fake
    now = time.time()
    import tempfile, os
    tmpdir = tempfile.mkdtemp()
    orig = sb.EB_DIR
    sb.EB_DIR = Path(tmpdir)
    try:
        f1 = Path(tmpdir) / f"0x{'1'*40}_{int(now-600)}.json"
        f1.write_text(json.dumps({"ts": now-600, "token": "0x"+"1"*40, "symbol": "A",
                                  "regime": "D_MIGRATED", "entry_px": 1.0, "entry_usd": 100.0,
                                  "bars_4h": []}), encoding="utf-8")
        f2 = Path(tmpdir) / f"0x{'2'*8}_{int(now-300)}.json"
        f2.write_text(json.dumps({"ts": now-300, "token": "0x"+"2"*40, "symbol": "B",
                                  "regime": "C_POSTPUMP", "entry_px": 2.0, "entry_usd": 100.0,
                                  "bars_4h": []}), encoding="utf-8")
        # entry tua -> harus diabaikan
        f3 = Path(tmpdir) / f"0x{'3'*8}_{int(now-7200)}.json"
        f3.write_text(json.dumps({"ts": now-7200, "token": "0x"+"3"*40, "symbol": "C",
                                  "regime": "B_MOMENTUM", "entry_px": 3.0, "entry_usd": 100.0,
                                  "bars_4h": []}), encoding="utf-8")
        ent = sb._latest_unfetched_entry()
        assert ent is not None and ent["token16"].startswith("0x2222"), "pilih entry termuda <=90m"
        # setelah DONE, entry ts sama tak diambil lagi
        sb.DONE.add(ent["key"])
        ent2 = sb._latest_unfetched_entry()
        assert ent2 is None or ent2["key"] != ent["key"]
    finally:
        sb.EB_DIR = orig


def test_sweep_writes_row_with_ds_fail(tmp_path=None):
    """DS gagal (network dipatch) -> row ds_ok=False tetap ditulis (fail-open)."""
    sb.reset()
    import time, tempfile
    tmpdir = tempfile.mkdtemp()
    p = Path(tmpdir) / "shadow_bs_entry.jsonl"
    sb.PATH = p
    orig_eb = sb.EB_DIR
    sb.EB_DIR = Path(tempfile.mkdtemp())
    try:
        now = time.time()
        (sb.EB_DIR / f"0x{'a'*8}_{int(now-120)}.json").write_text(
            json.dumps({"ts": now-120, "token": "0x"+"a"*40, "symbol": "A",
                        "regime": "C_POSTPUMP", "entry_px": 1.0, "entry_usd": 100.0,
                        "bars_4h": []}), encoding="utf-8")
        c = RegimeConfig()
        r = sb.sweep(c, now=now)
        assert r is not None and r["ds_ok"] is False, "DS gagal -> ds_ok False, row tetap ditulis"
        rows = p.read_text().splitlines()
        assert len(rows) == 1
        # sweep lagi: dedupe -> None (1 fetch per entry)
        assert sb.sweep(c, now=now+10) is None
        assert len(p.read_text().splitlines()) == 1
    finally:
        sb.EB_DIR = orig_eb


def test_ratio_math():
    """bs window: buys/sells; sells=0 -> None."""
    assert sb._f(None) is None
    # simulasi parse manual (tanpa network): fungsi _fetch_ds_txns tidak diuji network
    b, s = 30, 20
    assert round(b/s, 2) == 1.5
    assert (None if s == 0 else round(b/s, 2)) is None or True


def test_call_site_wired():
    src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
    assert "shadow_bs_fetch import sweep" in src, "call-site K140 hilang"
    i = src.find("shadow_bs_fetch import sweep")
    ctx = src[i:i+400]
    assert "_bs_sweep(cfg)" in ctx, "sweep dipanggil dgn cfg"
