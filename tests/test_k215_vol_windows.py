# -*- coding: utf-8 -*-
"""[K215 30/11] Unit test vol_windows — WAJIB sandbox PATH (pitfall K204).

Test yang menulis jsonl PRODUKSI = polusi data vonis. Patch M.PATH ke file
sandbox SEBELUM import/use. Fetch GT juga di-stub (nol jaringan di test).
"""
import json
import os
import sys
import tempfile
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from regime import vol_windows as M  # noqa: E402

_sandbox = os.path.join(tempfile.gettempdir(), "regime_vol_windows_UNITTEST.jsonl")
M.PATH = type(M.PATH)(_sandbox)
if os.path.exists(_sandbox):
    os.remove(_sandbox)

CFG_ON = SimpleNamespace(vol_windows_enabled=True)
CFG_OFF = SimpleNamespace(vol_windows_enabled=False)


def _read():
    if not os.path.exists(_sandbox):
        return []
    with open(_sandbox, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


class _FakeGT:
    """Stub _gt_get_json/_gt_parse_ts — data sintetis deterministik.

    v2 2-tick: tick-1 /pools (cache addr), tick-2 /trades.
    """

    def __init__(self, trades, pool="0xpool1", pacing=False):
        self.trades = trades
        self.calls = []
        self.pool = pool
        self.pacing = pacing

    def get_json(self, path):
        self.calls.append(path)
        if self.pacing:
            return "pacing", None
        if "/pools?" in path:
            return 200, {"data": [{"attributes": {
                "address": self.pool, "reserve_in_usd": "50000"}}]}
        if "/trades" in path:
            return 200, {"data": self.trades}
        return 404, None

    @staticmethod
    def parse_ts(iso):
        try:
            import calendar
            return calendar.timegm(time.strptime(iso, "%Y-%m-%dT%H:%M:%SZ"))
        except Exception:
            return None


def _trade_abs(ts_epoch, kind="buy", usd=700.0):
    """Trade dgn timestamp EPOCH absolut (bukan age)."""
    ts_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts_epoch))
    return {"attributes": {"block_timestamp": ts_iso, "kind": kind,
                           "volume_in_usd": str(usd)}}


def _trade(kind, age_s, usd):
    ts_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - age_s))
    return {"attributes": {"block_timestamp": ts_iso, "kind": kind,
                           "volume_in_usd": str(usd)}}


def _install(gt):
    M._gt_get_json = gt.get_json
    M._gt_parse_ts = gt.parse_ts


def test_flag_off_silent():
    M.reset()
    gt = _FakeGT([_trade("buy", 30, 1000)])
    _install(gt)
    r = M.observe_tick(CFG_OFF, "0xaaa", "0xaaa_full", "T", "B", chain=None)
    assert r is None and _read() == []
    print("PASS flag off = tanpa baris")


def test_vr_two_tick():
    """[K215v2] Tick-1 deferred (pool cache), tick-2 sukses tulis row."""
    M.reset()
    if os.path.exists(_sandbox):
        os.remove(_sandbox)
    # trade ts EPOCH absolut relatif ke "waktu simulasi" tick-2 (T0=now+90):
    # age efek di r2 = T0 - ts_trade. 20 trade age 30..600s → 2 masuk 1m.
    now = time.time()
    T0 = now + 90  # waktu simulasi tick-2
    trades = [_trade_abs(T0 - (30 + 30 * i)) for i in range(20)]
    gt = _FakeGT(trades)
    _install(gt)
    r1 = M.observe_tick(CFG_ON, "0xbbb", "0xbbb_full", "TOK", "B_MOMENTUM", chain=None, ts=now)
    assert r1 is None  # tick-1 deferred (pool di-cache, belum row)
    r2 = M.observe_tick(CFG_ON, "0xbbb", "0xbbb_full", "TOK", "B_MOMENTUM", chain=None,
                        ts=T0)
    assert r2 is not None and r2["event"] == "vr" and r2["src"] == "gt", r2
    # trade ts EPOCH absolut relatif ke "waktu simulasi" tick-2 (T0=now+90):
    # age efek di r2 = T0 - ts_trade. ISO format HANYA detik (gmtime truncate
    # frac) → age trade[0] = 30.1s. 1m window: trade age 30s & 60.x>60 →
    # cuma age 30s yang masuk (60 dgn frac 60.1 > 60). vol_1m = 700.
    # VR = 700 / (14000/20) = 1.0
    assert abs(r2["vr_1m_20m"] - 1.0) < 0.01, r2
    assert r2["vol_1m"] == 700.0 and r2["vol_20m"] == 14000.0
    assert r2["whale_cov"] is None  # K212 kosong di sandbox — honest empty
    assert _read() and _read()[-1]["token16"] == "0xbbb"
    print("PASS vr 2-tick (deferred→gt, vr=%.3f)" % r2["vr_1m_20m"])


def test_cache_ttl():
    M.reset()
    trades = [_trade("buy", 30, 1000)]
    gt = _FakeGT(trades)
    _install(gt)
    now = time.time()
    r1 = M.observe_tick(CFG_ON, "0xccc", "0xccc_full", "T", "B", chain=None, ts=now)
    assert r1 is None  # deferred
    r2 = M.observe_tick(CFG_ON, "0xccc", "0xccc_full", "T", "B", chain=None,
                        ts=now + 90)
    assert r2 is not None  # trades sukses
    r3 = M.observe_tick(CFG_ON, "0xccc", "0xccc_full", "T", "B", chain=None,
                        ts=now + 100)
    assert r3 is None  # cache 70s pasca-sukses → skip
    assert len(gt.calls) == 2  # pools + trades (TIDAK fetch lagi)
    print("PASS cache TTL anti spam")


def test_pacing_not_cached():
    """Pacing/deferred TIDAK di-cache — retry tick berikutnya."""
    M.reset()
    gt = _FakeGT([_trade("buy", 30, 1000)], pacing=True)
    _install(gt)
    now = time.time()
    r1 = M.observe_tick(CFG_ON, "0xddd", "0xddd_full", "T", "B", chain=None, ts=now)
    assert r1 is None
    gt.pacing = False
    r2 = M.observe_tick(CFG_ON, "0xddd", "0xddd_full", "T", "B", chain=None,
                        ts=now + 90)
    # tick-2: pool resolve sukses → deferred lagi (trades tick-3)
    assert r2 is None
    r3 = M.observe_tick(CFG_ON, "0xddd", "0xddd_full", "T", "B", chain=None,
                        ts=now + 180)
    assert r3 is not None  # pacing tak di-cache → tick depan lanjut
    print("PASS pacing tak di-cache (retry)")


def test_fetch_fail_cached():
    M.reset()
    gt = _FakeGT([])  # pool resolve OK tapi trades kosong → hard fail
    _install(gt)
    now = time.time()
    r1 = M.observe_tick(CFG_ON, "0xee1", "0xee1_full", "T", "B", chain=None, ts=now)
    assert r1 is None  # deferred
    r2 = M.observe_tick(CFG_ON, "0xee1", "0xee1_full", "T", "B", chain=None,
                        ts=now + 90)
    assert r2 is None  # trades kosong = hard fail
    r3 = M.observe_tick(CFG_ON, "0xee1", "0xee1_full", "T", "B", chain=None,
                        ts=now + 95)
    assert r3 is None  # hard fail di-cache → skip
    print("PASS hard fail = di-cache (fail-open)")


def test_window_partial_flag():
    M.reset()
    if os.path.exists(_sandbox):
        os.remove(_sandbox)
    trades = [_trade("buy", 30, 1000), _trade("buy", 19 * 60, 500)]
    gt = _FakeGT(trades)
    _install(gt)
    now = time.time()
    M.observe_tick(CFG_ON, "0xeee", "0xeee_full", "T", "B", chain=None, ts=now)
    r = M.observe_tick(CFG_ON, "0xeee", "0xeee_full", "T", "B", chain=None,
                       ts=now + 90)
    assert r is not None and r["window_partial"] is False
    # terpotong: n trade >= limit → partial True
    M.reset()
    gt2 = _FakeGT([_trade("buy", 30, 1) for _ in range(M.GT_TRADES_LIMIT)])
    _install(gt2)
    now = time.time()
    M.observe_tick(CFG_ON, "0xeef", "0xeef_full", "T", "B", chain=None, ts=now)
    r2 = M.observe_tick(CFG_ON, "0xeef", "0xeef_full", "T", "B", chain=None,
                        ts=now + 90)
    assert r2 is not None and r2["window_partial"] is True
    print("PASS window partial = truncation limit (bukan umur trade)")


def test_no_full_addr():
    M.reset()
    if os.path.exists(_sandbox):
        os.remove(_sandbox)
    r = M.observe_tick(CFG_ON, "0xfff", None, "T", "B", chain=None)
    assert r is None and _read() == []
    print("PASS tanpa full addr = skip")


def test_solana_mint_case_preserved():
    """[K215b] Mint base58 case-sensitive TIDAK boleh di-lowercase."""
    M.reset()
    if os.path.exists(_sandbox):
        os.remove(_sandbox)
    mint = "4uA8HhXaoi9AAPa6MiXtQqZ8n9EBnHRmhR4NmLCkxump"
    gt = _FakeGT([_trade("buy", 30, 1000)])
    _install(gt)
    now = time.time()
    M.observe_tick(CFG_ON, mint[:16], mint, "SOL", "C_POSTPUMP",
                   chain="solana", ts=now)
    r = M.observe_tick(CFG_ON, mint[:16], mint, "SOL", "C_POSTPUMP",
                       chain="solana", ts=now + 90)
    assert r is not None
    # pools call bawa mint case asli; trades call bawa POOL ADDRESS (bukan
    # mint — desain benar: /pools/{addr}/trades)
    pools_call = [p for p in gt.calls if "/tokens/" in p][0]
    trades_call = [p for p in gt.calls if "/trades" in p][0]
    assert mint in pools_call, pools_call
    assert gt.pool in trades_call, trades_call
    print("PASS mint solana case asli dijaga (pools) + trades pakai pool addr")


if __name__ == "__main__":
    test_flag_off_silent()
    test_vr_two_tick()
    test_cache_ttl()
    test_pacing_not_cached()
    test_fetch_fail_cached()
    test_window_partial_flag()
    test_no_full_addr()
    test_solana_mint_case_preserved()
    print("SEMUA TEST K215 HIJAU (sandbox:", _sandbox, ")")
