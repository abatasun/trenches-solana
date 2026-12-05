# -*- coding: utf-8 -*-
"""K139 (04/11) — SHADOW-IND-ENTRY: RSI-14 + price-change + vol_ratio saat BUY.
Log-only, nol gate (pola K137). Kontrak:
  * flag off -> nol tulis; flag on -> 1 baris JSON per BUY (dedupe token/jam)
  * RSI-14 Wilder benar (vektor gain/loss standar); None bila <15 close
  * pc1/pc3 dari close terakhir; vol_ratio formula sama engine (avg3/avg6)
  * fail-open: state rusak -> row dgn None tanpa raise
  * call-site: semua regime BUY (K137 C-only tetap terpisah)
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime import shadow_ind_entry as si  # noqa: E402
from regime.config import RegimeConfig  # noqa: E402


class _ST:
    def __init__(self, bars):
        self.bars_4h = bars
        self.mcap_usd = 2_000_000.0


def _bars(closes, vols=None):
    """bars_4h [ts,o,h,l,c,v] dari daftar close (o=h=l=c utk simpel)."""
    vols = vols or [100.0] * len(closes)
    return [[float(i), c, c, c, c, v] for i, (c, v) in enumerate(zip(closes, vols))]


def _cfg(**kw):
    c = RegimeConfig()
    object.__setattr__(c, "shadow_ind_entry_enabled", True)
    for k, v in kw.items():
        object.__setattr__(c, k, v)
    return c


def _tmp_path():
    sv_path = Path(tempfile.mkdtemp()) / "shadow_ind_entry.jsonl"
    si.PATH = sv_path
    return sv_path


def test_flag_off_no_write():
    si.reset()
    p = _tmp_path()
    c = _cfg()
    object.__setattr__(c, "shadow_ind_entry_enabled", False)
    r = si.observe_buy(c, _ST(_bars([1.0] * 20)), "0xa", "T", regime="C_POSTPUMP")
    assert r is None and not p.exists()


def test_write_dedupe():
    si.reset()
    p = _tmp_path()
    c = _cfg()
    st = _ST(_bars([1.0] * 20))
    assert si.observe_buy(c, st, "0xa", "T", regime="C_POSTPUMP") is not None
    assert si.observe_buy(c, st, "0xa", "T", regime="C_POSTPUMP") is None  # dedupe
    assert si.observe_buy(c, st, "0xb", "T2", regime="D_MIGRATED") is not None
    assert len(p.read_text().splitlines()) == 2


def test_rsi14_wilder_correct():
    # RSI dari pola deterministik: naik 1 selama 14 bar (al=0) -> 100
    closes = [1.0 + 0.01 * i for i in range(15)]
    assert si.rsi14_wilder(closes) == 100.0
    # turun terus -> 0
    closes2 = [2.0 - 0.01 * i for i in range(15)]
    assert si.rsi14_wilder(closes2) == 0.0
    # flat -> al==0 dan ag==0 -> 100 (tak terdefinisi; konvensi al==0)
    assert si.rsi14_wilder([1.0] * 15) == 100.0


def test_rsi_none_when_insufficient():
    si.reset()
    _tmp_path()
    r = si.observe_buy(_cfg(), _ST(_bars([1.0] * 10)), "0xc", "T", regime="C")
    assert r["rsi14"] is None and r["n_bars"] == 10


def test_pc_and_vr_correct():
    si.reset()
    _tmp_path()
    # closes 100 -> 103 (pc1=+3%), 6 bar vol 100 lalu 3 bar vol 200 (vr=2.0)
    closes = [100.0] * 6 + [102.0, 102.0, 103.0]
    vols = [100.0] * 6 + [200.0] * 3
    r = si.observe_buy(_cfg(), _ST(_bars(closes, vols)), "0xd", "T", regime="D_MIGRATED")
    assert r["pc1_pct"] == 0.98  # 103/102-1 dibulatkan 2
    assert r["vol_ratio"] == 2.0
    assert r["regime"] == "D_MIGRATED"


def test_fail_open_broken_state():
    si.reset()
    _tmp_path()
    class _Broken:
        pass
    r = si.observe_buy(_cfg(), _Broken(), "0xe", "T", regime="C")
    assert r is not None and r["rsi14"] is None


def test_config_flag_on_and_call_site_all_regimes():
    c = RegimeConfig()
    assert c.shadow_ind_entry_enabled is True  # [04/11 operator] nyala
    src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
    assert "shadow_ind_entry import observe_buy" in src, "call-site K139 hilang"
    i = src.find("shadow_ind_entry import observe_buy")
    ctx = src[max(0, i-300):i]
    # K139 utk SEMUA regime — tidak boleh dibatasi C_POSTPUMP di call-site sendiri
    assert 'ev.regime == "C_POSTPUMP"' not in ctx, "K139 harus semua regime"
