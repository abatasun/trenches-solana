# -*- coding: utf-8 -*-
"""K154 (07/11) — FALLBACK GECKOTERMINAL utk snapshot shadow (log-only, NOL gate).

Latar: DS bolong (429/down/error) pada sweep K140 = snapshot entry hilang
PERMANEN (DONE ditandai SEBELUM fetch, dedupe tanpa retry). K154: sweep kini
fallback GeckoTerminal (_fetch_gt_txns — /networks/robinhood/tokens/<addr>/
pools, chain 4663 terverifikasi live 07/11) bila DS tak menghasilkan data;
row sweep bawa ds_src: ds|gt|no_addr|none (audit sumber data).

Kontrak yang diuji (semua mock di level import/urlopen — TANPA network):
1. flag default ON (shadow_gt_fallback_enabled=True)
2. _fetch_gt_txns parse respons GT → bentuk output identik _fetch_ds_txns
   (bs_m5/m15/h1, buys/sells_h1, liq_usd; with_vol → vol_*/chg_*)
3. DS ok → TANPA call GT (fallback tak menyentuh jaringan)
4. DS gagal + flag ON → fallback GT terpanggil, row ds_ok=True ds_src=gt
5. DS gagal + flag OFF → row ds_ok=False ds_src=none (bentuk lama, tanpa GT)
6. GT pacing (dalam window 10s) → None tanpa urlopen
7. GT respons rusak/429 → None (fail-open), row tetap ds_ok=False ds_src=none
8. log-only: kontrak K140/K149 tak berubah (dedupe 1 fetch per entry tetap)
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime.config import RegimeConfig  # noqa: E402
from regime import shadow_bs_fetch as sb  # noqa: E402

_GT_JSON = json.dumps({"data": [{
    "attributes": {
        "name": "TEST / USDG 1%",
        "reserve_in_usd": "36562.8196",
        "volume_usd": {"m5": "12.5", "m15": "80.25", "h1": "900.5"},
        "price_change_percentage": {"m5": "0", "m15": "-1.2", "h1": "-3.79"},
        "transactions": {
            "m5": {"buys": 0, "sells": 0, "buyers": 0, "sellers": 0},
            "m15": {"buys": 12, "sells": 5, "buyers": 9, "sellers": 4},
            "h1": {"buys": 23, "sells": 3, "buyers": 20, "sellers": 3},
        },
    }
}]})


class _FakeResp:
    def __init__(self, payload):
        self._p = payload.encode() if isinstance(payload, str) else payload

    def read(self):
        return self._p

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Cfg:
    def __init__(self, gt=True, vol=False):
        self.shadow_bs_entry_enabled = True
        self.shadow_gt_fallback_enabled = gt
        self.shadow_vol_snapshot_enabled = vol


def _setup_sweep(monkeypatch, tmp_path, ds_result, gt_payload=_GT_JSON):
    """Siapkan sweep: 1 entry muda + mock DS (hasil tetap) + mock urlopen GT."""
    sb.reset()
    sb._GT_LAST["ts"] = 0.0
    monkeypatch.setattr(sb, "PATH", tmp_path / "bs_entry154.jsonl")
    monkeypatch.setattr(sb, "EB_DIR", tmp_path / "eb")
    sb.EB_DIR.mkdir(exist_ok=True)
    now = time.time()
    (sb.EB_DIR / f"0x{'a'*40}_{int(now-120)}.json").write_text(
        json.dumps({"ts": now - 120, "token": "0x" + "a" * 40, "symbol": "A",
                    "regime": "B_MOMENTUM", "entry_px": 1.0, "entry_usd": 100.0,
                    "bars_4h": []}), encoding="utf-8")
    monkeypatch.setattr(sb, "_full_addr_of", lambda t16: "0x" + "a" * 40)
    ds_calls = {"n": 0}

    def _fake_ds(addr, with_vol=False):
        ds_calls["n"] += 1
        return ds_result

    monkeypatch.setattr(sb, "_fetch_ds_txns", _fake_ds)
    gt_calls = {"n": 0}

    def _fake_urlopen(req, timeout=None):
        gt_calls["n"] += 1
        return _FakeResp(gt_payload)

    monkeypatch.setattr(sb.urllib.request, "urlopen", _fake_urlopen)
    return ds_calls, gt_calls


def test_k154_flag_default_on():
    c = RegimeConfig()
    assert getattr(c, "shadow_gt_fallback_enabled", False) is True


def test_k154_gt_parse_shape_identical_ds(monkeypatch):
    """Parse GT → bentuk output identik _fetch_ds_txns (drop-in)."""
    sb._GT_LAST["ts"] = 0.0
    monkeypatch.setattr(sb.urllib.request, "urlopen", lambda req, timeout=None: _FakeResp(_GT_JSON))
    out = sb._fetch_gt_txns("0xabc", with_vol=False)
    assert out is not None
    assert out["liq_usd"] == 36562.8196
    assert out["bs_h1"] == round(23 / 3, 2)
    assert out["buys_h1"] == 23.0 and out["sells_h1"] == 3.0
    assert out["bs_m5"] is None  # 0 sells → tak terdefinisi (semantik DS sama)
    assert not any(k.startswith(("vol_", "chg_")) for k in out)
    # with_vol=True → vol_*/chg_* dari volume_usd / price_change_percentage
    sb._GT_LAST["ts"] = 0.0
    out2 = sb._fetch_gt_txns("0xabc", with_vol=True)
    assert out2["vol_h1"] == 900.5 and out2["chg_h1"] == -3.79
    assert out2["vol_m15"] == 80.25 and out2["chg_m15"] == -1.2


def test_k154_ds_ok_no_gt_call(tmp_path, monkeypatch):
    """DS ok → fallback TIDAK menyentuh jaringan (0 urlopen GT)."""
    ds_ok = {"bs_h1": 7.67, "buys_h1": 23.0, "sells_h1": 3.0, "liq_usd": 45_000.0}
    ds_calls, gt_calls = _setup_sweep(monkeypatch, tmp_path, ds_ok)
    row = sb.sweep(_Cfg(gt=True), now=time.time())
    assert row is not None and ds_calls["n"] == 1
    assert gt_calls["n"] == 0, "DS ok → nol call GT"
    assert row["ds_ok"] is True and row["ds_src"] == "ds"
    assert row["bs_h1"] == 7.67


def test_k154_ds_fail_gt_fallback(tmp_path, monkeypatch):
    """DS gagal + flag ON → fallback GT mengisi row (ds_ok=True, ds_src=gt)."""
    ds_calls, gt_calls = _setup_sweep(monkeypatch, tmp_path, None)
    row = sb.sweep(_Cfg(gt=True), now=time.time())
    assert row is not None
    assert ds_calls["n"] == 1 and gt_calls["n"] == 1
    assert row["ds_ok"] is True and row["ds_src"] == "gt"
    assert row["bs_h1"] == round(23 / 3, 2) and row["liq_usd"] == 36562.8196
    assert row["buys_h1"] == 23.0 and row["sells_h1"] == 3.0


def test_k154_ds_fail_flag_off_no_gt(tmp_path, monkeypatch):
    """DS gagal + flag OFF → tanpa GT, row bentuk lama (ds_ok=False, ds_src=none)."""
    ds_calls, gt_calls = _setup_sweep(monkeypatch, tmp_path, None)
    row = sb.sweep(_Cfg(gt=False), now=time.time())
    assert row is not None
    assert gt_calls["n"] == 0, "flag off → nol call GT"
    assert row["ds_ok"] is False and row["ds_src"] == "none"
    assert row["bs_h1"] is None and row["liq_usd"] is None


def test_k154_gt_pacing_blocks_second_call(monkeypatch):
    """GT pacing: call kedua dalam window 10s → None TANPA urlopen."""
    sb._GT_LAST["ts"] = 0.0
    calls = {"n": 0}

    def _fake_urlopen(req, timeout=None):
        calls["n"] += 1
        return _FakeResp(_GT_JSON)

    monkeypatch.setattr(sb.urllib.request, "urlopen", _fake_urlopen)
    assert sb._fetch_gt_txns("0xabc") is not None
    assert calls["n"] == 1
    assert sb._fetch_gt_txns("0xabc") is None, "dalam window pacing → None"
    assert calls["n"] == 1, "pacing → nol urlopen kedua"


def test_k154_gt_broken_response_fail_open(monkeypatch):
    """GT 429/respons rusak → None (fail-open), tak pernah raise."""
    sb._GT_LAST["ts"] = 0.0

    def _boom(req, timeout=None):
        raise OSError("429")

    monkeypatch.setattr(sb.urllib.request, "urlopen", _boom)
    assert sb._fetch_gt_txns("0xabc") is None
    sb._GT_LAST["ts"] = 0.0
    monkeypatch.setattr(sb.urllib.request, "urlopen",
                        lambda req, timeout=None: _FakeResp('{"data": []}'))
    assert sb._fetch_gt_txns("0xabc") is None
    sb._GT_LAST["ts"] = 0.0
    monkeypatch.setattr(sb.urllib.request, "urlopen",
                        lambda req, timeout=None: _FakeResp("bukan json"))
    assert sb._fetch_gt_txns("0xabc") is None


def test_k154_ds_and_gt_both_fail_row_still_written(tmp_path, monkeypatch):
    """DS gagal + GT gagal → row tetap ditulis (audit chain K140 utuh, ds_ok=False)."""
    ds_calls, gt_calls = _setup_sweep(monkeypatch, tmp_path, None, gt_payload="")
    # urlopen raise → GT None
    def _boom(req, timeout=None):
        raise OSError("net down")

    monkeypatch.setattr(sb.urllib.request, "urlopen", _boom)
    row = sb.sweep(_Cfg(gt=True), now=time.time())
    assert row is not None, "fail-open: row tetap ditulis"
    assert row["ds_ok"] is False and row["ds_src"] == "none"
    # dedupe: sweep kedua tak fetch apa pun (kontrak K140)
    assert sb.sweep(_Cfg(gt=True), now=time.time() + 5) is None
