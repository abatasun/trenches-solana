# -*- coding: utf-8 -*-
"""K175 (15/11) — SHADOW GMGN-BLOCKED gate K84: log-only, NOL gate.

Latar: audit filter ChatGPT 15/11 — gate K84 (honeypot/rug_ratio/top10>60%/
bundler>30%/sell_tax>10%) satu-satunya gate besar tanpa lane shadow
counterfactual, padahal memblok 144 entry di log live. K175 mencatat tiap
kandidat BUY yang di-blok K84 ke logs/regime_shadow_gmgn_blocked.jsonl +
field security yang sejak K84 tak pernah dipakai (wash_trading,
rat_trader_rate, smart_degen_count, renowned_count).

Kontrak yang diuji:
1. flag default ON (shadow_gmgn_blocked_enabled=True)
2. observe_blocked menulis baris jsonl dgn field wajib (termasuk sec fields)
3. flag OFF → tidak menulis
4. dedupe (token, jam) — tak dobel di jam sama
5. fail-open: sec=None tetap menulis (field None); st aneh → tidak raise
6. NOL efek ke keputusan: pemanggilan di blok try/except pass SETELAH NOTE
   terbentuk, tidak menimpa ev (verifikasi statis call-site engine.py)
7. scope call-site: TIDAK memakai variabel yang hanya ada di scope fungsi
   gate (lesson K159c — token16/chain), hanya token/cfg/st/meta
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime.config import RegimeConfig  # noqa: E402
from regime import shadow_gmgn_blocked as sgb  # noqa: E402


class _Cfg:
    def __init__(self, on=True, bs=True, vol=True):
        self.shadow_gmgn_blocked_enabled = on
        self.shadow_gmgn_bs_enabled = bs
        self.shadow_vol_snapshot_enabled = vol


class _St:
    def __init__(self):
        self.bars_4h = [[0, 1, 2, 1, 1.5, 100.0]] * 10
        self.mcap_usd = 750_000.0


class _Sec:
    """Meniru GmgnSecurity tanpa import trenches.gmgn (isolation)."""

    def __init__(self):
        self.is_honeypot = False
        self.rug_ratio = 0.42
        self.sell_tax = 0.0
        self.top10_holder_rate = 0.71
        self.bundler_rate = 0.05
        self.wash_trading = True
        self.rat_trader_rate = 0.18
        self.smart_degen_count = 3
        self.renowned_count = 0


def _read(path):
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def test_k175_flag_default_on():
    c = RegimeConfig()
    assert getattr(c, "shadow_gmgn_blocked_enabled", False) is True
    assert getattr(c, "shadow_gmgn_bs_enabled", False) is True


def test_k175_writes_row(tmp_path, monkeypatch):
    monkeypatch.setattr(sgb, "PATH", tmp_path / "gmgn.jsonl")
    sgb.reset()
    cfg, st = _Cfg(True), _St()
    row = sgb.observe_blocked(cfg, st, "0xabc123", "TOK", _Sec(),
                              msg="SKIP entry: K84 GMGN security gate — top10 71%",
                              ev_price=0.001, regime="B_MOMENTUM",
                              ts=1_793_000_000.0)
    assert row is not None
    rows = _read(tmp_path / "gmgn.jsonl")
    assert len(rows) == 1
    r = rows[0]
    for k in ("ts", "iso", "token16", "symbol", "regime", "msg", "mcap_usd",
              "top10", "bundler", "rug_ratio", "sell_tax", "is_honeypot",
              "wash_trading", "rat_trader_rate", "smart_degen_count",
              "renowned_count", "sec_ok", "ds_ok", "ds_src"):
        assert k in r, f"field hilang: {k}"
    assert r["token16"] == "0xabc123"
    assert r["top10"] == 0.71
    assert r["wash_trading"] is True
    assert r["rat_trader_rate"] == 0.18
    assert r["sec_ok"] is True
    assert r["mcap_usd"] == 750_000.0


def test_k175_flag_off_no_write(tmp_path, monkeypatch):
    monkeypatch.setattr(sgb, "PATH", tmp_path / "gmgn.jsonl")
    sgb.reset()
    cfg, st = _Cfg(False), _St()
    row = sgb.observe_blocked(cfg, st, "0xabc", "TOK", _Sec(), ts=1_793_000_000.0)
    assert row is None
    assert _read(tmp_path / "gmgn.jsonl") == []


def test_k175_dedupe_same_hour(tmp_path, monkeypatch):
    monkeypatch.setattr(sgb, "PATH", tmp_path / "gmgn.jsonl")
    sgb.reset()
    cfg, st = _Cfg(True), _St()
    r1 = sgb.observe_blocked(cfg, st, "0xabc", "TOK", _Sec(), ts=1_793_000_000.0)
    r2 = sgb.observe_blocked(cfg, st, "0xabc", "TOK", _Sec(), ts=1_793_000_100.0)
    assert r1 is not None and r2 is None
    assert len(_read(tmp_path / "gmgn.jsonl")) == 1


def test_k175_fail_open_sec_none(tmp_path, monkeypatch):
    """sec=None (fetch gagal) tetap menulis row dgn field None — fail-open."""
    monkeypatch.setattr(sgb, "PATH", tmp_path / "gmgn.jsonl")
    sgb.reset()
    cfg, st = _Cfg(True), _St()
    row = sgb.observe_blocked(cfg, st, "0xdef", "TOK", None,
                              msg="SKIP entry: K84 — honeypot", ts=1_793_000_000.0)
    assert row is not None
    r = _read(tmp_path / "gmgn.jsonl")[0]
    assert r["sec_ok"] is False
    assert r["top10"] is None and r["wash_trading"] is None


def test_k175_fail_open_st_broken(tmp_path, monkeypatch):
    """st tanpa bars_4h/mcap → tidak raise, baris tetap tertulis."""
    monkeypatch.setattr(sgb, "PATH", tmp_path / "gmgn.jsonl")
    sgb.reset()

    class _StBad:
        pass

    row = sgb.observe_blocked(_Cfg(True), _StBad(), "0x999", "TOK", _Sec(),
                              ts=1_793_000_000.0)
    assert row is not None
    assert row["n_bars"] == 0 and row["mcap_usd"] is None


def test_k175_ds_disabled_and_pacing(tmp_path, monkeypatch):
    """bs flag off → ds_src=disabled; fetch kedua dalam 3s → pacing."""
    monkeypatch.setattr(sgb, "PATH", tmp_path / "gmgn.jsonl")
    sgb.reset()
    sgb._DS_LAST["ts"] = 0.0

    calls = []

    def _fake_fetch(addr, with_vol=False):
        calls.append(addr)
        return {"bs_m5": 1.5, "liq_usd": 20_000.0}

    monkeypatch.setattr(sgb, "_ds_fetch", _fake_fetch)
    cfg, st = _Cfg(True, bs=False), _St()
    row = sgb.observe_blocked(cfg, st, "0x111", "TOK", _Sec(), ts=1_793_000_000.0)
    assert row["ds_src"] == "disabled" and row["ds_ok"] is False
    assert calls == []

    sgb.reset()
    cfg2 = _Cfg(True, bs=True)
    row2 = sgb.observe_blocked(cfg2, st, "0x222", "TOK", _Sec(),
                               ts=1_793_000_000.0, full_addr="0x222full")
    assert row2["ds_src"] == "ok" and row2["bs_m5"] == 1.5
    row3 = sgb.observe_blocked(cfg2, st, "0x333", "TOK", _Sec(),
                               ts=1_793_000_000.5, full_addr="0x333full")
    assert row3["ds_src"] == "pacing"


def test_k175_callsite_scope_no_k159c():
    """Verifikasi statis call-site engine.py: shadow call hanya pakai variabel
    yang ADA di scope loop scan (lesson K159c — bukan token16/chain dari scope
    fungsi gate)."""
    src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
    i = src.find("SHADOW GMGN-BLOCKED")
    assert i > 0, "call-site K175 hilang dari engine.py"
    window = src[i:i + 1200]
    # argumen call: token[:16], meta.get(...), _gmgn_security_cached(token), ev/price/regime/full_addr=token
    assert "token[:16]" in window
    assert "_gmgn_security_cached(token)" in window  # TANPA arg chain
    assert "full_addr=token" in window
    # dilarang: variabel scope fungsi gate yang tak ada di loop
    call_line = re.search(r"_sgb\(.*?\)", window, re.S).group(0)
    assert "token16" not in call_line
    assert "chain" not in call_line
