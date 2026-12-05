# -*- coding: utf-8 -*-
"""K155 (07/11) — VOL-RATIO USD buy/sell via GT /trades (opsi A: sweep K140 saja).

Latar: DS tak punya split buy/sell USD. Kasus VOLT: tx-count 250:26
(buy-dominated) tapi USD $8K:$10K (sell-dominated) = distribusi whale tak
terbaca. Opsi A (disetujui operator): sweep fetch GT /pools/<pool>/trades
(per-trade kind + volume_in_usd) → vr_usd_/vbuy_/vsell_ m5/m15/h1 +
gt_trades_n + vr_gt_ok di row shadow_bs_entry.

Kontrak yang diuji (semua mock — TANPA jaringan):
1. flag default ON (shadow_volratio_gt_enabled=True)
2. agregasi benar: 10 buy ×$100 + 1 sell ×$2000 (kasus VOLT) →
   vr_usd_h1=0.05 WALAUPUN tx-count 10:1 (buy-dominated) — inti K155
3. jendela: trade 20 menit lalu masuk h1, TIDAK masuk m5/m15
4. trades tua (>3600s) diabaikan; sells=0 → vr_usd None, vbuy tetap terisi
5. sweep flag ON → row bawa vr_usd_* + vr_gt_ok=True; GT bolong →
   vr_gt_ok=False tanpa vr_usd_* (fail-open, row tetap ditulis)
6. sweep flag OFF → TANPA key vr_usd_*/vr_gt_ok (bentuk K154 utuh)
7. timestamp aneh / volume kosong → tak crash (fail-open)
8. pool resolve gagal (respons kosong) → None
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime.config import RegimeConfig  # noqa: E402
from regime import shadow_bs_fetch as sb  # noqa: E402


def _trade(kind: str, vol: float, age_s: float, bad_ts: str | None = None) -> dict:
    ts_iso = bad_ts or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - age_s))
    return {"attributes": {"kind": kind, "volume_in_usd": str(vol),
                           "block_timestamp": ts_iso}}


def _pools_resp(addr="0xpool1"):
    return {"data": [{"attributes": {"address": addr, "reserve_in_usd": "1000"}}]}


class _Cfg:
    def __init__(self, vr=True, gt_fb=False):
        self.shadow_bs_entry_enabled = True
        self.shadow_gt_fallback_enabled = gt_fb
        self.shadow_vol_snapshot_enabled = False
        self.shadow_volratio_gt_enabled = vr


def _quiet_gt(monkeypatch):
    """Nol sleep di pacing internal utk test."""
    monkeypatch.setattr(sb, "_GT_MIN_INTERVAL_S", 0.0)
    monkeypatch.setattr(sb, "_GT_TRADES_GAP_S", 0.0)
    sb._GT_LAST["ts"] = 0.0


def test_k155_flag_default_on():
    c = RegimeConfig()
    assert getattr(c, "shadow_volratio_gt_enabled", False) is True


def test_k155_volt_case_usd_vs_txcount(monkeypatch):
    """INTI K155: 10 buy kecil + 1 sell besar → vr_usd<1 meski tx 10:1 buy-dominated."""
    _quiet_gt(monkeypatch)
    trades = {"data": [_trade("buy", 100.0, 60 * i) for i in range(10)]
              + [_trade("sell", 2000.0, 90)]}
    seq = iter([(200, _pools_resp()), (200, trades)])

    monkeypatch.setattr(sb, "_gt_get_json", lambda path: next(seq))
    out = sb._fetch_gt_volratio("0xabc")
    assert out is not None and out["gt_trades_n"] == 11
    assert out["vbuy_h1"] == 1000.0 and out["vsell_h1"] == 2000.0
    assert out["vr_usd_h1"] == 0.5, "USD sell-dominated terbaca (blind-spot VOLT tertutup)"
    assert out["vr_usd_m15"] == 0.5


def test_k155_window_membership(monkeypatch):
    """Trade 20 menit lalu → h1 saja; m5/m15 kosong → vr None, vbuy/vsell 0."""
    _quiet_gt(monkeypatch)
    trades = {"data": [_trade("buy", 500.0, 1200)]}
    seq = iter([(200, _pools_resp()), (200, trades)])
    monkeypatch.setattr(sb, "_gt_get_json", lambda path: next(seq))
    out = sb._fetch_gt_volratio("0xabc")
    assert out["vbuy_h1"] == 500.0
    assert out["vbuy_m5"] == 0.0 and out["vbuy_m15"] == 0.0
    assert out["vr_usd_h1"] is None and out["vsell_h1"] == 0.0  # 0 sell → tak terdefinisi


def test_k155_stale_and_bad_rows(monkeypatch):
    """Trades tua >3600s + timestamp rusak + volume kosong → diabaikan, tak crash."""
    _quiet_gt(monkeypatch)
    trades = {"data": [
        _trade("buy", 100.0, 4000),                       # tua → skip
        _trade("sell", 100.0, 60, bad_ts="bukan-iso"),    # ts rusak → skip
        _trade("buy", 50.0, 30),                          # valid
    ]}
    seq = iter([(200, _pools_resp()), (200, trades)])
    monkeypatch.setattr(sb, "_gt_get_json", lambda path: next(seq))
    out = sb._fetch_gt_volratio("0xabc")
    assert out is not None and out["gt_trades_n"] == 3
    assert out["vbuy_h1"] == 50.0 and out["vsell_h1"] == 0.0


def test_k155_pools_empty_and_error(monkeypatch):
    """Pool kosong / GT error → None (fail-open, tak pernah raise)."""
    _quiet_gt(monkeypatch)
    monkeypatch.setattr(sb, "_gt_get_json", lambda path: (200, {"data": []}))
    assert sb._fetch_gt_volratio("0xabc") is None
    monkeypatch.setattr(sb, "_gt_get_json", lambda path: (429, None))
    assert sb._fetch_gt_volratio("0xabc") is None
    monkeypatch.setattr(sb, "_gt_get_json", lambda path: (_ for _ in ()).throw(OSError("x")))
    assert sb._fetch_gt_volratio("0xabc") is None


def _setup_sweep(monkeypatch, tmp_path, vr_payload, ds_ok=True):
    sb.reset()
    monkeypatch.setattr(sb, "PATH", tmp_path / "bs_entry155.jsonl")
    monkeypatch.setattr(sb, "EB_DIR", tmp_path / "eb")
    sb.EB_DIR.mkdir(exist_ok=True)
    now = time.time()
    (sb.EB_DIR / f"0x{'a'*40}_{int(now-120)}.json").write_text(
        json.dumps({"ts": now - 120, "token": "0x" + "a" * 40, "symbol": "A",
                    "regime": "B_MOMENTUM", "entry_px": 1.0, "entry_usd": 100.0,
                    "bars_4h": []}), encoding="utf-8")
    monkeypatch.setattr(sb, "_full_addr_of", lambda t16: "0x" + "a" * 40)
    monkeypatch.setattr(sb, "_fetch_ds_txns",
                        lambda addr, with_vol=False: ({"bs_h1": 7.67} if ds_ok else None))
    vr_calls = {"n": 0}

    def _fake_vr(addr):
        vr_calls["n"] += 1
        return vr_payload

    monkeypatch.setattr(sb, "_fetch_gt_volratio", _fake_vr)
    return vr_calls


_VR_OK = {"vr_usd_m5": None, "vr_usd_m15": 0.8, "vr_usd_h1": 0.8,
          "vbuy_m5": 0.0, "vbuy_m15": 8000.0, "vbuy_h1": 8000.0,
          "vsell_m5": 0.0, "vsell_m15": 10000.0, "vsell_h1": 10000.0,
          "gt_trades_n": 276}


def test_k155_sweep_row_has_vr_when_flag_on(tmp_path, monkeypatch):
    vr_calls = _setup_sweep(monkeypatch, tmp_path, _VR_OK)
    row = sb.sweep(_Cfg(vr=True), now=time.time())
    assert row is not None and vr_calls["n"] == 1
    assert row["vr_gt_ok"] is True
    assert row["vr_usd_h1"] == 0.8 and row["vbuy_h1"] == 8000.0
    assert row["vsell_h1"] == 10000.0 and row["gt_trades_n"] == 276
    assert row["ds_ok"] is True and row["ds_src"] == "ds"


def test_k155_sweep_vr_fail_open(tmp_path, monkeypatch):
    """GT /trades bolong → vr_gt_ok=False, row tetap ditulis tanpa vr_usd_*."""
    _setup_sweep(monkeypatch, tmp_path, None, ds_ok=False)
    row = sb.sweep(_Cfg(vr=True), now=time.time())
    assert row is not None, "fail-open: row tetap ditulis"
    assert row["vr_gt_ok"] is False
    assert not any(k.startswith("vr_usd_") for k in row)
    assert row["ds_ok"] is False  # DS gagal + K154 flag off → bolong tercatat


def test_k155_sweep_flag_off_k154_shape(tmp_path, monkeypatch):
    """Flag OFF → bentuk K154 utuh: tanpa vr_usd_* TANPA vr_gt_ok, nol call."""
    vr_calls = _setup_sweep(monkeypatch, tmp_path, _VR_OK)
    row = sb.sweep(_Cfg(vr=False), now=time.time())
    assert row is not None and vr_calls["n"] == 0, "flag off → nol call volratio"
    assert not any(k.startswith("vr_usd_") for k in row)
    assert "vr_gt_ok" not in row
    assert row["bs_h1"] == 7.67  # inti K140 tetap
