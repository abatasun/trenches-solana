# -*- coding: utf-8 -*-
"""K137 (04/11) — SHADOW-VR-ENTRY C_POSTPUMP: log-only, nol gate.

Kontrak (mirror shadow_exit):
  * flag shadow_vr_entry_enabled=False -> observe_buy return None, TANPA tulis file
  * flag True -> tulis 1 baris JSON per BUY C (dedupe per token per jam)
  * vr=None bila bars_4h<9 (fail-honest, bukan fail-closed)
  * vr terhitung benar bila bars cukup (avg 3 terakhir / avg 6 sebelumnya)
  * tak pernah raise (fail-open) — error ditelan
  * NOL efek ke keputusan: observe_buy hanya menulis file log
  * call-site terpasang di engine utk BUY C_POSTPUMP saja
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime import shadow_vr_entry as svr  # noqa: E402
from regime.config import RegimeConfig  # noqa: E402


class _ST:
    def __init__(self, bars, mcap=2_000_000.0):
        self.bars_4h = bars
        self.mcap_usd = mcap


def _bars(n, vol=100.0):
    return [[float(i), 1.0, 1.0, 1.0, 1.0, vol] for i in range(n)]


def _cfg(**kw):
    c = RegimeConfig()
    object.__setattr__(c, "shadow_vr_entry_enabled", True)
    for k, v in kw.items():
        object.__setattr__(c, k, v)
    return c


def _write_to(tmpdir, monkey_path=True):
    """Arahkan PATH shadow_vr_entry ke file tmp."""
    p = Path(tmpdir) / "shadow_vr_entry.jsonl"
    svr.PATH = p
    return p


def test_flag_off_no_write(tmp_path=None):
    svr.reset()
    tmp = tempfile.mkdtemp()
    p = _write_to(tmp)
    c = _cfg()
    object.__setattr__(c, "shadow_vr_entry_enabled", False)
    r = svr.observe_buy(c, _ST(_bars(12)), "0xabc", "TOK", ev_price=1.0)
    assert r is None and not p.exists(), "flag off = nol tulis"


def test_basic_write_and_dedupe():
    svr.reset()
    tmp = tempfile.mkdtemp()
    p = _write_to(tmp)
    c = _cfg()
    st = _ST(_bars(12))
    r1 = svr.observe_buy(c, st, "0xabc", "TOK", ev_price=1.0)
    assert r1 is not None and p.exists()
    rows = [json.loads(l) for l in p.read_text().splitlines()]
    assert len(rows) == 1
    # dedupe: BUY kedua dalam jam sama utk token sama = tidak menulis lagi
    r2 = svr.observe_buy(c, st, "0xabc", "TOK", ev_price=1.0)
    assert r2 is None
    assert len(p.read_text().splitlines()) == 1
    # token lain = tulis lagi
    r3 = svr.observe_buy(c, st, "0xdef", "TOK2", ev_price=1.0)
    assert r3 is not None
    assert len(p.read_text().splitlines()) == 2


def test_vr_none_when_bars_insufficient():
    svr.reset()
    tmp = tempfile.mkdtemp()
    p = _write_to(tmp)
    r = svr.observe_buy(_cfg(), _ST(_bars(4)), "0x111", "T", ev_price=1.0)
    assert r is not None and r["vr"] is None and r["n_bars"] == 4


def test_vr_computed_correctly():
    svr.reset()
    tmp = tempfile.mkdtemp()
    _write_to(tmp)
    # 9 bar: 3 terakhir vol=200, 6 sebelumnya vol=100 -> vr=2.0
    bars = _bars(6, vol=100.0) + _bars(3, vol=200.0)
    r = svr.observe_buy(_cfg(), _ST(bars), "0x222", "T", ev_price=1.0)
    assert r["vr"] == 2.0, r
    # vr < 1: volume meredam (absorb) — kasus khas C
    bars2 = _bars(6, vol=400.0) + _bars(3, vol=100.0)
    r2 = svr.observe_buy(_cfg(), _ST(bars2), "0x333", "T", ev_price=1.0)
    assert r2["vr"] == 0.25, r2


def test_fail_open_on_garbage_state():
    svr.reset()
    tmp = tempfile.mkdtemp()
    _write_to(tmp)
    # state tanpa atribut apa pun -> tetap return row (vr=None) tanpa raise
    class _Broken:
        pass
    r = svr.observe_buy(_cfg(), _Broken(), "0x444", "T", ev_price=1.0)
    assert r is not None and r["vr"] is None


def test_config_flag_exists():
    c = RegimeConfig()
    assert c.shadow_vr_entry_enabled is True  # [04/11 operator] shadow nyala


def test_call_site_wired_c_only():
    src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
    assert "shadow_vr_entry import observe_buy" in src, "call-site K137 hilang"
    # hanya C_POSTPUMP
    i = src.find("shadow_vr_entry import observe_buy")
    ctx = src[max(0, i-400):i]
    assert 'ev.regime == "C_POSTPUMP"' in ctx, "gate call-site harus C_POSTPUMP saja"
