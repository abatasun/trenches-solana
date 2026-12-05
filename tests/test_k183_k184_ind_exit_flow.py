# -*- coding: utf-8 -*-
"""K183/K184 (16/11) — uji analyzer OOS ind_exit + flow-snapshot ind-exit.

K183 tools/ind_exit_oos.py (analyzer offline, read-only):
  * rule_of: FF1 flow-flip / FF2 vol-collapse / FF3 signal-flip / FF4 gabungan
  * join: trigger → SELL nyata pertama <= 7 hari; would_pct tanpa look-ahead
    (live_px snapshot saat keputusan)
  * OOS split-waktu + n<10 → WARN (tidak boleh disimpulkan)

K184 shadow_ind_exit.py flow-snapshot (log-only, nol gate):
  * flag flow off → row bentuk K143 murni (tanpa key baru)
  * flag flow on + DS mock → buys_/sells_/vol_/chg_ + ds_flow + sm_sells/sm_usd
  * ds_flow = vol_m15/(vol_m15+vol_h1); None bila vol kosong
  * sm dari cache gmgn_signals.jsonl (kind=sm_exit, <=24j, match token16[:16]);
    NOL call GMGN (file cache di-mock via tmp dir)
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from regime import shadow_ind_exit as sie  # noqa: E402
from regime.config import RegimeConfig  # noqa: E402
import ind_exit_oos as analyzer  # noqa: E402


class _Pos:
    def __init__(self, price=0.001, bars=2):
        self.price = price
        self.bars = bars


class _ST:
    def __init__(self, bars):
        self.bars_4h = bars


def _bars(closes, vols=None):
    vols = vols or [100.0] * len(closes)
    return [[float(i), c, c, c, c, v] for i, (c, v) in enumerate(zip(closes, vols))]


def _cfg(**kw):
    c = RegimeConfig()
    for k, v in kw.items():
        object.__setattr__(c, k, v)
    return c


def _tmp_sie_path():
    p = Path(tempfile.mkdtemp()) / "shadow_ind_exit.jsonl"
    sie.PATH = p
    return p


# ══════════════ K183: analyzer ══════════════

def test_rule_of_all_branches():
    # [K185a] aturan flip membaca bs_m5 (DS tanpa m15)
    base = {"bs_m5": 0.8, "bs_h1": 0.9, "vol_ratio": 0.9,
            "rsi14": 50.0, "pc1_pct": 0.1}
    assert analyzer.rule_of(base) == "FF1"
    assert analyzer.rule_of({**base, "vol_ratio": 0.6}) == "FF4"   # FF1 & vr<0.8
    # FF2: vol collapse tanpa bs lengkap
    assert analyzer.rule_of({"bs_m5": None, "bs_h1": None,
                             "vol_ratio": 0.4, "rsi14": 60.0, "pc1_pct": 1.0}) == "FF2"
    # FF3: rsi rendah + pc negatif + bs_m5<1 (tapi h1 >=1 → bukan FF1)
    assert analyzer.rule_of({"bs_m5": 0.9, "bs_h1": 1.2,
                             "vol_ratio": 1.0, "rsi14": 40.0, "pc1_pct": -1.5}) == "FF3"
    # data kosong → None (fail-open)
    assert analyzer.rule_of({}) is None
    # bs_m5 >=1 & h1 >=1 & vr sehat → None
    assert analyzer.rule_of({"bs_m5": 2.0, "bs_h1": 2.0,
                             "vol_ratio": 1.5, "rsi14": 60.0, "pc1_pct": 1.0}) is None


def test_would_pct_no_lookahead():
    row = {"entry_px": 0.010, "live_px": 0.011}
    assert round(analyzer.would_pct_of(row), 2) == 10.0
    assert analyzer.would_pct_of({"entry_px": None, "live_px": 1.0}) is None
    assert analyzer.would_pct_of({"entry_px": 0.0, "live_px": 1.0}) is None


def test_join_matches_first_sell_after_trigger():
    snap = [{"ts": 1000.0, "token16": "0xabc", "bar_ts": 900.0,
             "entry_px": 1.0, "live_px": 0.9, "pnl_pct": -10.0,
             "bs_m5": 0.5, "bs_m15": 0.6, "bs_h1": 0.7, "vol_ratio": 1.0}]
    closes = {"0xabc": [(1000.0 + 3600.0, -20.0, "TOK")]}  # tepat 1 jam sesudah
    joined = analyzer.join(snap, closes)
    assert len(joined) == 1
    r = joined[0]
    assert r["rule"] == "FF1"
    assert r["would_pct"] == -10.0
    assert r["actual_pct"] == -20.0
    assert r["hold_h"] == 1.0
    # SELL SEBELUM trigger → tidak boleh ke-match (no look-ahead)
    closes2 = {"0xabc": [(500.0, -99.0, "TOK")]}
    r2 = analyzer.join(snap, closes2)[0]
    assert "actual_pct" not in r2


def test_load_snapshots_dedupe_on_restart():
    tmp = Path(tempfile.mkdtemp()) / "s.jsonl"
    row = json.dumps({"ts": 100.0, "token16": "0xa", "bar_ts": 50.0})
    tmp.write_text(row + "\n" + row + "\n" +
                   json.dumps({"ts": 200.0, "token16": "0xa", "bar_ts": 51.0}) + "\n",
                   encoding="utf-8")
    rows = analyzer.load_snapshots(str(tmp))
    assert len(rows) == 2          # duplikat restart (sama ts+bar_ts) dibuang
    assert rows[0]["ts"] == 100.0  # PALING AWAL yang disimpan


def test_oos_split_and_stat():
    rows = []
    for i in range(20):
        rows.append({"ts": float(i), "rule": "FF1", "would_pct": 0.0,
                     "actual_pct": -10.0, "token16": f"0x{i}",
                     "entry_px": 1.0, "live_px": 1.0})
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        # injeksi via fungsi internal: panggil _stat dua sisi manual
        ts = sorted(analyzer._f(r["ts"]) for r in rows)
        cut = ts[len(ts) // 2]
        tr = [r for r in rows if analyzer._f(r["ts"]) < cut]
        oo = [r for r in rows if analyzer._f(r["ts"]) >= cut]
        s_tr, s_oo = analyzer._stat(tr), analyzer._stat(oo)
    assert "n=10" in s_tr and "n=10" in s_oo
    assert "hemat $+100" in s_tr   # would 0 vs actual -10 → +10 pp × $1000


# ══════════════ K184: flow-snapshot ══════════════

def test_k184_flow_off_row_like_k143():
    sie.reset()
    _tmp_sie_path()
    c = _cfg(shadow_ind_exit_flow_enabled=False)
    st = _ST(_bars([1.0] * 20))
    sie._ds_fetch = lambda full: {"bs_m5": 1.0, "bs_m15": 1.2, "bs_h1": 1.1,
                                  "liq_usd": 90_000.0, "buys_m15": 12.0,
                                  "sells_m15": 10.0, "vol_m15": 5000.0,
                                  "chg_m15": 1.0, "vol_h1": 20000.0, "chg_h1": 3.0}
    sie._DS_LAST["ts"] = 0.0
    r = sie.observe_bar(c, st, "0xa", "T", "B_MOMENTUM", _Pos(price=1.0),
                        1.0, "0xaaa", bar_ts=1000.0)
    assert r is not None
    assert "buys_m15" not in r and "ds_flow" not in r and "sm_sells" not in r


def test_k184_flow_on_fields_and_ds_flow():
    # [K185a] DS live 16/11 tak punya window m15 → mock respons m5+h1 (bentuk nyata)
    sie.reset()
    _tmp_sie_path()
    c = _cfg()  # flow on + vol snapshot on (default)
    st = _ST(_bars([1.0] * 20))
    sie._ds_fetch = lambda full: {"bs_m5": 1.2, "bs_h1": 1.1,
                                  "liq_usd": 90_000.0, "buys_m5": 12.0,
                                  "sells_m5": 10.0, "vol_m5": 3000.0,
                                  "chg_m5": 1.0, "vol_h1": 9000.0, "chg_h1": 3.0}
    sie._DS_LAST["ts"] = 0.0
    r = sie.observe_bar(c, st, "0xa", "T", "B_MOMENTUM", _Pos(price=1.0),
                        1.0, "0xaaa", bar_ts=1100.0)
    assert r["buys_m5"] == 12.0 and r["sells_m5"] == 10.0
    assert r["vol_m5"] == 3000.0 and r["chg_h1"] == 3.0
    assert "vol_m15" not in r and r["bs_m15"] is None  # window tak ada di DS
    # ds_flow = 3000/(3000+9000) = 0.25 → flow menyusut
    assert r["ds_flow"] == 0.25
    # sm cache kosong → None (fail-open, nol call GMGN)
    assert r["sm_sells"] is None and r["sm_usd"] is None


def test_k184_ds_flow_none_when_vol_missing():
    sie.reset()
    _tmp_sie_path()
    c = _cfg()
    st = _ST(_bars([1.0] * 20))
    sie._ds_fetch = lambda full: {"bs_m5": 1.0, "bs_h1": 1.1,
                                  "liq_usd": 90_000.0}  # respons tanpa vol
    sie._DS_LAST["ts"] = 0.0
    r = sie.observe_bar(c, st, "0xa", "T", "C_POSTPUMP", _Pos(price=1.0),
                        1.0, "0xaaa", bar_ts=1200.0)
    assert r["ds_flow"] is None and r["vol_m5"] is None


def test_k184_sm_exit_from_cache():
    sie.reset()
    _tmp_sie_path()
    # _sm_exit_from_cache membaca <ROOT>/logs/gmgn_signals.jsonl — ROOT module
    # di-patch ke tmp dir (baca-saja produksi tidak disentuh; restore di finally).
    logs = Path(tempfile.mkdtemp()) / "logs"
    logs.mkdir(parents=True)
    now = __import__("time").time()
    tok = "0xaab" + "0" * 40
    (logs / "gmgn_signals.jsonl").write_text(
        json.dumps({"ts": now - 3600, "kind": "sm_exit", "token": tok,
                    "n_sm_sells": 3, "total_usd": 12000.0}) + "\n" +
        json.dumps({"ts": now - 100000, "kind": "sm_exit", "token": tok,
                    "n_sm_sells": 9, "total_usd": 99000.0}) + "\n" +
        json.dumps({"ts": now - 10, "kind": "kol_call", "token": tok}) + "\n",
        encoding="utf-8")
    import regime.shadow_ind_exit as mod
    orig = mod.ROOT
    try:
        mod.ROOT = logs.parent
        n, usd = mod._sm_exit_from_cache("0xaab" + "0" * 11)
        assert n == 3 and usd == 12000.0     # yang terbaru (<24j), bukan yang basi
        n2, u2 = mod._sm_exit_from_cache("0xzzzzzzzzzzzzzzzz")
        assert n2 is None and u2 is None     # token tak ada di cache
    finally:
        mod.ROOT = orig


def test_k184_end_to_end_row_written_with_flow():
    # [K185a] mock respons m5+h1 (bentuk DS live tanpa m15)
    sie.reset()
    p = _tmp_sie_path()
    c = _cfg()
    st = _ST(_bars([1.0 + 0.01 * i for i in range(20)]))
    sie._ds_fetch = lambda full: {"bs_m5": 0.4, "bs_h1": 0.8,
                                  "liq_usd": 50_000.0, "buys_m5": 4.0,
                                  "sells_m5": 7.0, "vol_m5": 1000.0,
                                  "chg_m5": -2.0, "vol_h1": 8000.0, "chg_h1": -1.0}
    sie._DS_LAST["ts"] = 0.0
    r = sie.observe_bar(c, st, "0xa", "T", "D_MIGRATED", _Pos(price=1.0),
                        0.98, "0xaaa", bar_ts=1300.0)
    assert r is not None
    lines = p.read_text(encoding="utf-8").splitlines()
    j = json.loads(lines[-1])
    assert j["bs_m5"] == 0.4 and j["ds_flow"] == 0.11  # 1000/9000
    # vonis analyzer di atas row nyata: FF1 (net-sell 2 window)
    assert analyzer.rule_of(j) == "FF1"


# K185b: GT flow cache

def test_k185b_gt_flow_cache_read():
    import time as _t
    sie.reset()
    _tmp_sie_path()
    import regime.shadow_ind_exit as mod
    orig_root = mod.ROOT
    try:
        tmp = Path(tempfile.mkdtemp())
        (tmp / 'logs').mkdir()
        tok = '0xcc' + '0' * 14
        (tmp / 'logs' / 'gt_flow_cache.jsonl').write_text(
            json.dumps({'ts': _t.time() - 600, 'token16': tok,
                        'vr_usd_m5': 0.4, 'vr_usd_m15': 0.7, 'vr_usd_h1': 1.1,
                        'vbuy_m5': 100.0, 'vsell_m5': 250.0, 'gt_trades_n': 42}) + chr(10),
            encoding='utf-8')
        mod.ROOT = tmp
        c = _cfg()
        st = _ST(_bars([1.0] * 20))
        sie._ds_fetch = lambda full: {}          # DS kosong -> fallback GT
        sie._DS_LAST['ts'] = 0.0
        r = sie.observe_bar(c, st, tok, 'T', 'B_MOMENTUM', _Pos(price=1.0),
                            1.0, tok + 'ef' * 13, bar_ts=1400.0)
        assert r['vr_usd_m5'] == 0.4 and r['vr_usd_m15'] == 0.7
        assert r['gt_trades_n'] == 42 and r['gt_flow_age_s'] is not None
        # analyzer: bs_ kosong -> fallback vr_usd_ (m5 0.4<1 tapi h1 1.1 -> bukan FF1)
        assert analyzer.rule_of(r) is None
    finally:
        mod.ROOT = orig_root


def test_k185b_gt_flow_cache_stale():
    import time as _t
    sie.reset()
    _tmp_sie_path()
    import regime.shadow_ind_exit as mod
    orig_root = mod.ROOT
    try:
        tmp = Path(tempfile.mkdtemp())
        (tmp / 'logs').mkdir()
        tok = '0xdd' + '0' * 14
        (tmp / 'logs' / 'gt_flow_cache.jsonl').write_text(
            json.dumps({'ts': _t.time() - 3 * 3600, 'token16': tok,
                        'vr_usd_m5': 0.4}) + chr(10), encoding='utf-8')
        mod.ROOT = tmp
        assert mod._gt_flow_from_cache(tok) == {}   # >2 jam = basi -> {}
    finally:
        mod.ROOT = orig_root
