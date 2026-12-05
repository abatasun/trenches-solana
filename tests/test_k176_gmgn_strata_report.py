# -*- coding: utf-8 -*-
"""K176 (15/11) — test GMGN-STRATA di shadow_blocked_report (log-only, nol gate).

Kontrak yang diuji (fixture deterministik, NOL network/RPC):
1. load_blocked_rows: sumber gmgn (K175 jsonl) ikut tergabung + fields security
   (top10/bundler/wash_trading) terbawa.
2. gmgn_strata_lines: parse alasan blok dari msg (top10/bundler/rug_ratio/
   sell_tax/honeypot) → strata; agregasi token-unik; lapis top10-band 3 zona.
3. report(): bagian GMGN muncul dgn header GMGN-STRATA.
4. fail-open: row tanpa msg/fields kosong → strata "sec-kosong/fail-open".
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(r"D:/bots/trenches-playbook-bot")
TOOLS = str(ROOT / "tools")


@pytest.fixture()
def mod(tmp_path, monkeypatch):
    if TOOLS not in sys.path:
        sys.path.insert(0, TOOLS)
    import shadow_blocked_report as m
    monkeypatch.setattr(m, "LOGS", tmp_path)
    monkeypatch.setattr(m, "STATE_DIR", tmp_path / "regime_state")
    monkeypatch.setattr(m, "JOURNAL", tmp_path / "regime_journal.csv")
    monkeypatch.setattr(m, "SOURCES", [
        ("gmgn", tmp_path / "regime_shadow_gmgn_blocked.jsonl", "entry_px"),
    ])
    m.reset_resolve_cache()
    return m


ADDR_FULL = "0x" + "ab" * 20  # 42 char


def _write(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def _state(tmp_path, addr, bars):
    p = tmp_path / "regime_state" / f"{addr}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"token": addr, "bars_4h": bars}), encoding="utf-8")


def _gmgn_row(ts, px=1.0, msg="SKIP entry: K84 GMGN security gate — top10 71%",
              top10=0.71, **extra):
    d = {"ts": ts, "token16": ADDR_FULL, "symbol": "TOK", "entry_px": px,
         "mcap_usd": 800_000.0, "liq_usd": 60_000.0, "top10": top10,
         "bundler": 0.05, "rug_ratio": 0.1, "sell_tax": 0.0,
         "wash_trading": False, "regime": "B_MOMENTUM", "msg": msg}
    d.update(extra)
    return d


# ---------------------------------------------------------------- 1
def test_k176_load_blocked_rows_gmgn_source(mod, tmp_path):
    _write(tmp_path / "regime_shadow_gmgn_blocked.jsonl",
           [_gmgn_row(100.0),
            _gmgn_row(101.0, px=0.0),      # px<=0 → tolak
            {"ts": 102.0, "token16": "x"}]  # px hilang → tolak
           )
    rows = mod.load_blocked_rows()
    assert len(rows) == 1
    r = rows[0]
    assert r["gate"] == "gmgn"
    assert r["top10"] == 0.71
    assert r["wash_trading"] is False
    assert r["bundler"] == 0.05


# ---------------------------------------------------------------- 2
def test_k176_strata_parses_reasons(mod, tmp_path):
    _write(tmp_path / "regime_shadow_gmgn_blocked.jsonl", [
        _gmgn_row(100.0, msg="SKIP entry: K84 GMGN security gate — top10 71%"),
        _gmgn_row(200.0, msg="SKIP entry: K84 GMGN security gate — honeypot",
                  top10=None),
        _gmgn_row(300.0, msg="SKIP entry: K84 GMGN security gate — top10 65%, bundler 40%",
                  top10=0.65),
        _gmgn_row(400.0, msg="."),  # tanpa alasan → sec-kosong/fail-open
    ])
    rows = mod.load_blocked_rows()
    bars_cache = {"addr": {}}
    lines = mod.gmgn_strata_lines(rows, bars_cache, 86400.0)
    text = "\n".join(lines)
    assert "GMGN-STRATA" in text
    assert "top10>71%" in text
    assert "honeypot" in text
    assert "top10>65%+bundler" in text
    assert "sec-kosong/fail-open" in text


# ---------------------------------------------------------------- 3
def test_k176_top10_bands(mod, tmp_path):
    """Tiga zona top10 terpisah: <25% lolos kedua ambang; 25-60% zona ChatGPT; >60% bot."""
    _write(tmp_path / "regime_shadow_gmgn_blocked.jsonl", [
        _gmgn_row(100.0, msg="K84 — top10 40%", top10=0.40),
        _gmgn_row(200.0, msg="K84 — top10 70%", top10=0.70),
        _gmgn_row(300.0, msg="K84 — top10 20%", top10=0.20),
    ])
    rows = mod.load_blocked_rows()
    lines = mod.gmgn_strata_lines(rows, {"addr": {}}, 86400.0)
    text = "\n".join(lines)
    assert "top10 25-60% (zona saran ChatGPT)" in text
    assert "top10 >60% (ambang bot sekarang)" in text
    assert "top10 <25% (lolos kedua ambang)" in text


# ---------------------------------------------------------------- 4
def test_k176_report_includes_gmgn(mod, tmp_path):
    """report() utuh: GMGN muncul per horizon dgn verdict + strata."""
    _state(tmp_path, ADDR_FULL, [
        [100.0, 0.9, 1.1, 0.8, 1.0, 100.0],        # bar sekitar blok
        [200_000.0, 0.9, 1.2, 0.8, 0.95, 100.0],   # T+24j pertama (close 0.95)
    ])
    _write(tmp_path / "regime_shadow_gmgn_blocked.jsonl",
           [_gmgn_row(100.0, px=1.0)])
    out = mod.report(horizons_h=(24.0,))
    assert "GMGN" in out
    assert "GMGN-STRATA" in out
    assert "lot hipotetis" in out          # label eksplisit
    assert "NO-DATA" in out or "avg" in out


# ---------------------------------------------------------------- 5
def test_k176_fail_open_empty_and_broken(mod, tmp_path):
    (tmp_path / "regime_shadow_gmgn_blocked.jsonl").write_text("{rusak\n", encoding="utf-8")
    rows = mod.load_blocked_rows()
    assert rows == []
    out = mod.report()
    assert "tidak ada baris blok" in out
    # file hilang juga fail-open
    (tmp_path / "regime_shadow_gmgn_blocked.jsonl").unlink()
    assert mod.load_blocked_rows() == []
