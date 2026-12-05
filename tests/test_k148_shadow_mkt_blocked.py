# -*- coding: utf-8 -*-
"""K148 (06/11) — SHADOW MARKET-BLOCKED gate K11(ii): log-only, NOL gate.

Latar: operator minta ukur kinerja/biaya gate market-dump tanpa mematikannya
(mematikan saat dump -7% = data tercemar). K148 mencatat tiap kandidat BUY
yang di-blok market-dump ke logs/regime_shadow_mkt_blocked.jsonl utk
pengukuran forward (counterfactual "seandainya lolos").

Kontrak yang diuji:
1. flag default ON (shadow_mkt_blocked_enabled=True)
2. observe_blocked menulis baris jsonl dgn field wajib
3. flag OFF → tidak menulis
4. dedupe (token, jam) — tak dobel di jam sama
5. fail-open: st aneh/None-ish → return None / field None, tidak raise
6. NOL efek ke keputusan: pemanggilan di blok try/except pass SETELAH NOTE
   terbentuk, tidak menimpa ev; nilai global mcap tak berubah oleh shadow
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime.config import RegimeConfig  # noqa: E402
from regime import shadow_mkt_blocked as smb  # noqa: E402


class _Cfg:
    def __init__(self, on=True):
        self.shadow_mkt_blocked_enabled = on


class _St:
    def __init__(self):
        self.bars_4h = [[0, 1, 2, 1, 1.5, 100.0]] * 10
        self.mcap_usd = 45_000.0


def _read(path):
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def test_k148_flag_default_on():
    c = RegimeConfig()
    assert getattr(c, "shadow_mkt_blocked_enabled", False) is True


def test_k148_writes_row(tmp_path, monkeypatch):
    monkeypatch.setattr(smb, "PATH", tmp_path / "mkt.jsonl")
    smb.reset()
    cfg, st = _Cfg(True), _St()
    row = smb.observe_blocked(cfg, st, "0xabc", "TOK", -7.3, -3.0,
                              msg="SKIP entry: market dump (global mcap 24h -7.3% < -3.0%)",
                              ev_price=0.001, regime="B_MOMENTUM", ts=1_793_000_000.0)
    assert row is not None
    rows = _read(smb.PATH)
    assert len(rows) == 1
    r = rows[0]
    for k in ("ts", "iso", "token16", "symbol", "mcap_24h_pct", "dump_pct",
              "mcap_usd", "entry_px", "regime", "msg", "n_bars"):
        assert k in r, f"field {k} hilang"
    assert r["mcap_24h_pct"] == -7.3 and r["dump_pct"] == -3.0
    assert r["n_bars"] == 10 and r["token16"] == "0xabc"
    assert r["regime"] == "B_MOMENTUM"


def test_k148_flag_off_no_write(tmp_path, monkeypatch):
    monkeypatch.setattr(smb, "PATH", tmp_path / "mkt2.jsonl")
    smb.reset()
    assert smb.observe_blocked(_Cfg(False), _St(), "0xdef", "T2", -7.0, -3.0,
                               ts=1_793_000_000.0) is None
    assert _read(smb.PATH) == []


def test_k148_dedupe_same_hour(tmp_path, monkeypatch):
    monkeypatch.setattr(smb, "PATH", tmp_path / "mkt3.jsonl")
    smb.reset()
    cfg, st, ts = _Cfg(True), _St(), 1_793_000_000.0
    assert smb.observe_blocked(cfg, st, "0x111", "T3", -7.0, -3.0, ts=ts) is not None
    assert smb.observe_blocked(cfg, st, "0x111", "T3", -7.0, -3.0, ts=ts + 600) is None
    assert len(_read(smb.PATH)) == 1


def test_k148_fail_open_no_raise(tmp_path, monkeypatch):
    monkeypatch.setattr(smb, "PATH", tmp_path / "mkt4.jsonl")
    smb.reset()

    class _Empty:
        pass

    cfg = _Cfg(True)
    # st tanpa atribut bars_4h/mcap_usd
    assert smb.observe_blocked(cfg, _Empty(), "0x222", "T4", None, -3.0,
                               ts=1_793_000_000.0) is not None
    rows = _read(smb.PATH)
    assert rows[-1]["mcap_24h_pct"] is None   # None global → disimpan None (fail-honest)
    assert rows[-1]["mcap_usd"] is None
    # NaN → disimpan None
    smb.reset()
    assert smb.observe_blocked(cfg, _St(), "0x223", "T4b", float("nan"), -3.0,
                               ts=1_793_000_000.0) is not None
    assert _read(smb.PATH)[-1]["mcap_24h_pct"] is None


def test_k148_no_gate_effect_engine_side():
    # kontrak log-only: pemanggilan shadow_mkt_blocked harus SETELAH NOTE
    # market-dump terbentuk, di dalam try/except pass, dan tidak menimpa ev
    src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
    i0 = src.index("# K11(ii) fix: market dump")
    i1 = src.index("# K11(i) fix: re-entry D cooldown")
    blk = src[i0:i1]
    assert "shadow_mkt_blocked" in blk
    assert "observe_blocked" in blk
    assert "except Exception:" in blk and "pass" in blk
    # observe_blocked tidak boleh menimpa ev / mengubah ev.kind
    seg = blk[blk.index("from .shadow_mkt_blocked"):]
    assert not re.search(r"ev\s*=\s*", seg), "K148 tidak boleh menimpa ev"
    # ev sudah NOTE sebelum shadow dipanggil
    assert blk.index('ev = gated_mkt') < blk.index("from .shadow_mkt_blocked")
