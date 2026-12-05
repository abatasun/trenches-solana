# -*- coding: utf-8 -*-
"""C3 — tes sampler shadow on-chain.

Semua ketergantungan disuntik (reader/pin_fn/clock) → NOL jaringan, deterministik.
Yang diuji: fail-open (error tidak melempar), verdict dua lapis (HARD vs ADVISORY),
jatah waktu per siklus, dedup, penulisan JSONL, dan pembentukan 8 kolom jurnal.
"""
import json

import pytest

from regime import shadow_onchain as so


class FakeView:
    block_number = 84_613_349
    block_hash = "0x" + "ab" * 32


class FakeClock:
    def __init__(self, t=1_700_000_000.0):
        self.t = float(t)

    def __call__(self):
        return self.t

    def tick(self, dt):
        self.t += float(dt)
        return self.t


def reader(hard=0.01, usd=0.05, px=0.0026, native=1.05e-6, boom=None,
           advance=None, clock=None, kind="v4"):
    """Reader palsu: px on-chain + pembanding DS dgn dev yang bisa diatur."""
    def r(item, view):
        if advance and clock is not None:
            clock.tick(advance)
        if boom is not None:
            raise boom
        return {"px_usd": px, "px_base_in_quote": native,
                "ds_px_usd": px * (1 + usd / 100.0),
                "ds_px_native": native * (1 + hard / 100.0),
                "quote_kind": "eth", "kind": kind, "tick": 137599,
                "tick_ok": True, "tick_dev_pct": 0.002,
                "block": view.block_number, "block_hash": view.block_hash,
                "anchor": 2488.52, "base_is_c0": False}
    return r


def make(tmp_path, **kw):
    clock = kw.pop("clock", None) or FakeClock()
    kw.setdefault("reader", reader())
    kw.setdefault("pin_fn", lambda: FakeView())
    return so.OnchainShadow(path=tmp_path / "shadow.jsonl", clock=clock, **kw)


def rows(p):
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


TOK = "0x7eebda046d3c1234567890abcdef1234567890ab"


def tok(n):
    """Token sintetis 40 hex dgn prefix unik (token16 = 16 char pertama)."""
    return "0x" + f"{n:02x}" + "ab" * 19


# ---------- dasar ----------
def test_nonaktif_tidak_menulis(tmp_path):
    sh = make(tmp_path, enabled=False)
    assert sh.sample_now(TOK, cycle=1) is None
    assert sh.add(TOK, cycle=1) is False
    st = sh.flush(cycle=1)
    assert st["enabled"] is False
    assert rows(sh.path) == []
    assert list(sh.cols(TOK[:16])) == [""] * len(so.COLS)


def test_sample_now_tulis_jsonl_dan_8_kolom(tmp_path):
    sh = make(tmp_path)
    rec = sh.sample_now(TOK, symbol="TEST", pool="0x" + "11" * 32, px_api=0.00261,
                        px_src="bar4h", ev_kind="BUY", cycle=7)
    assert rec is not None and rec["verdict"] in ("OK", "WARN")
    assert rec["block"] == FakeView.block_number
    assert rec["block_hash"] == FakeView.block_hash
    got = rows(sh.path)
    assert len(got) == 1 and got[0]["token"] == TOK
    cols = sh.cols(TOK[:16])
    assert len(cols) == len(so.COLS) == 8
    assert cols[0] == "0.0026"                      # px_onchain
    assert cols[3] == "v4"                          # onchain_kind
    assert cols[4] == str(FakeView.block_number)    # onchain_block
    assert cols[5] == FakeView.block_hash[:so.HASH_KEEP]
    assert cols[6] == "OK"
    assert float(cols[1]) == pytest.approx(0.01, abs=1e-6)   # dev HARD (ETH-terms)


def test_flush_pakai_satu_pin_untuk_semua(tmp_path):
    pins = {"n": 0}

    def pin():
        pins["n"] += 1
        return FakeView()

    sh = make(tmp_path, pin_fn=pin)
    sh.add(TOK, symbol="A", pool="0x" + "11" * 32, cycle=3)
    sh.add("0x96003d7d4f1234567890abcdef1234567890abcd", symbol="B", cycle=3)
    assert sh.pending_count() == 2
    st = sh.flush(cycle=3)
    assert st["n"] == 2 and st["skip"] == 0 and st["block"] == FakeView.block_number
    assert pins["n"] == 1                       # satu blockTag per siklus
    assert len(rows(sh.path)) == 2
    assert sh.pending_count() == 0              # antrean dikosongkan


def test_dedup_token_sama_sekali(tmp_path):
    sh = make(tmp_path)
    sh.add(TOK, px_api=1.0, cycle=1)
    sh.add(TOK, px_api=2.0, cycle=1)
    assert sh.pending_count() == 1
    sh.flush(cycle=1)
    got = rows(sh.path)
    assert len(got) == 1 and got[0]["px_api"] == 2.0


def test_fallback_block_dari_view(tmp_path):
    """Regresi LIVE: reader nyata TIDAK mengembalikan block/block_hash →
    fallback ke view. (Bug ini lolos unit test awal & ketangkap smoke live.)"""
    def r(item, view):
        return {"px_usd": 0.0026, "px_base_in_quote": 1.05e-6, "ds_px_usd": 0.0026,
                "ds_px_native": 1.05e-6, "quote_kind": "eth", "kind": "v4",
                "tick": 137599, "tick_ok": True, "tick_dev_pct": 0.0,
                "agree": True, "anchor": 2488.0}      # tanpa block/block_hash
    sh = make(tmp_path, reader=r)
    rec = sh.sample_now(TOK, symbol="S", pool="0xpool", px_api=0.0026, cycle=2)
    assert rec["block"] == FakeView.block_number
    assert rec["block_hash"] == FakeView.block_hash
    assert sh.cols(TOK[:16])[4] == str(FakeView.block_number)


# ---------- fail-open ----------
def test_reader_error_jadi_no_data_tanpa_melempar(tmp_path):
    sh = make(tmp_path, reader=reader(boom=RuntimeError("execution reverted")))
    sh.add(TOK, cycle=1)
    st = sh.flush(cycle=1)
    assert st["no_data"] == 1 and st["ok"] == 0
    got = rows(sh.path)
    assert got[-1]["verdict"] == so.NO_DATA
    assert "RuntimeError" in got[-1]["err"]
    assert list(sh.cols(TOK[:16])) == [""] * 8   # fail-closed: tanpa angka


def test_pin_gagal_semua_no_data(tmp_path):
    def pin():
        raise TimeoutError("semua hop cooldown")

    sh = make(tmp_path, pin_fn=pin)
    sh.add(TOK, cycle=1)
    sh.add("0x96003d7d4f1234567890abcdef1234567890abcd", cycle=1)
    st = sh.flush(cycle=1)                       # tidak boleh melempar
    assert st["no_data"] == 2 and st["n"] == 2
    assert "TimeoutError" in st["err"]
    assert all(r["verdict"] == so.NO_DATA for r in rows(sh.path))


def test_sample_now_pin_gagal_tidak_melempar(tmp_path):
    def pin():
        raise ValueError("hop kosong")

    sh = make(tmp_path, pin_fn=pin)
    rec = sh.sample_now(TOK, cycle=2)
    assert rec["verdict"] == so.NO_DATA and "pin" in rec["err"]
    assert list(sh.cols(TOK[:16])) == [""] * 8


# ---------- verdict dua lapis ----------
def test_dev_hard_besar_jadi_fail_dan_tetap_ditulis(tmp_path):
    sh = make(tmp_path, reader=reader(hard=3.0, usd=3.0))
    rec = sh.sample_now(TOK, cycle=1)
    assert rec["verdict"] == "FAIL"
    assert any("ETH-terms" in x for x in rec["reasons"])
    cols = sh.cols(TOK[:16])
    assert cols[6] == "FAIL" and cols[0] != ""    # angka tetap dicatat + label FAIL


def test_ds_tertinggal_jadi_warn_bukan_fail(tmp_path):
    sh = make(tmp_path, reader=reader(hard=0.05, usd=3.0))
    rec = sh.sample_now(TOK, cycle=1)
    assert rec["verdict"] == "WARN"
    assert "priceUsd DS" in (rec["warn"] or "")
    assert sh.cols(TOK[:16])[6] == "WARN"


def test_harga_kosong_jadi_fail(tmp_path):
    def r(item, view):
        return {"px_usd": None, "px_base_in_quote": None, "ds_px_usd": None,
                "ds_px_native": None, "quote_kind": "eth", "kind": "v3",
                "tick_ok": True, "block": 1, "block_hash": "0xaa"}

    sh = make(tmp_path, reader=r)
    rec = sh.sample_now(TOK, cycle=1)
    assert rec["verdict"] == "FAIL" and "harga kosong" in rec["reasons"]


# ---------- jatah waktu ----------
def test_budget_per_siklus_melewati_sisa(tmp_path):
    clock = FakeClock()
    sh = make(tmp_path, clock=clock, budget_s=2.5,
              reader=reader(advance=1.0, clock=clock))
    for i in range(5):
        sh.add(tok(i), cycle=9)
    st = sh.flush(cycle=9)
    assert st["n"] == 3 and st["skip"] == 2
    assert len(rows(sh.path)) == 3


def test_sample_now_hormati_budget(tmp_path):
    clock = FakeClock()
    sh = make(tmp_path, clock=clock, budget_s=0.0,
              reader=reader(advance=0.5, clock=clock))
    assert sh.sample_now(TOK, cycle=4) is not None
    assert sh.sample_now("0x96003d7d4f1234567890abcdef1234567890abcd", cycle=4) is None
    assert sh.stats["budget_skip"] == 1
    # siklus baru → jatah segar
    assert sh.sample_now(TOK, cycle=5) is not None


def test_ttl_kolom_kadaluarsa(tmp_path):
    clock = FakeClock()
    sh = make(tmp_path, clock=clock, ttl_s=60.0)
    sh.sample_now(TOK, cycle=1)
    assert sh.cols(TOK[:16])[0] != ""
    clock.tick(61)
    assert list(sh.cols(TOK[:16])) == [""] * 8
    assert sh.latest(TOK[:16]) is not None        # record mentah tetap ada (audit)


# ---------- statistik ----------
def test_statistik_dan_teks(tmp_path):
    sh = make(tmp_path)
    sh.sample_now(TOK, cycle=1)
    sh.add(TOK, cycle=2)
    sh.flush(cycle=2)
    assert sh.stats["n"] == 2 and sh.stats["ok"] + sh.stats["warn"] == 2
    txt = so.stats_text(sh.stats)
    assert "OK=" in txt and "block=" in txt
    assert so.stats_text({"enabled": False}) == "nonaktif"


# ---------------------------------------------------------------- [C4] depth_reader
def test_c4_tanpa_depth_reader_tak_ada_kunci_depth(tmp_path):
    s = make(tmp_path)
    assert s.depth_reader is None
    rec = s.sample_now("0x" + "aa" * 20, cycle=1)
    assert rec["verdict"] in ("OK", "WARN", "FAIL")
    assert "depth_m2_usd" not in rec and "depth_err" not in rec


def test_c4_depth_reader_hasil_di_merge(tmp_path):
    s = make(tmp_path, depth_reader=lambda it, view, r: {"depth_m2_usd": "123.45",
                                                         "impact_entry_pct": "0.4"})
    rec = s.sample_now("0x" + "aa" * 20, cycle=1)
    assert rec["depth_m2_usd"] == "123.45" and rec["impact_entry_pct"] == "0.4"
    assert rec["px_onchain"] is not None          # kolom C3 tetap utuh
    assert rows(s.path)[0]["depth_m2_usd"] == "123.45"


def test_c4_depth_reader_error_tidak_melempar(tmp_path):
    def boom(it, view, r):
        raise RuntimeError("rpc mati")
    s = make(tmp_path, depth_reader=boom)
    rec = s.sample_now("0x" + "aa" * 20, cycle=1)
    assert rec["depth_err"] == "RuntimeError: rpc mati"
    assert rec["px_onchain"] is not None          # C3 tak boleh ikut jatuh


def test_c4_depth_reader_hasil_bukan_dict_diabaikan(tmp_path):
    s = make(tmp_path, depth_reader=lambda it, view, r: "bukan-dict")
    rec = s.sample_now("0x" + "aa" * 20, cycle=1)
    assert rec["px_onchain"] is not None and "depth_err" not in rec


def test_c4_reader_gagal_tidak_repot_depth_reader(tmp_path):
    dipanggil = []
    def dr(it, view, r):
        dipanggil.append(1)
        return {}
    s = make(tmp_path, reader=reader(boom=ValueError("gagal")), depth_reader=dr)
    rec = s.sample_now("0x" + "aa" * 20, cycle=1)
    assert rec["verdict"] == so.NO_DATA and dipanggil == []   # tak ada data -> tak dihitung


class Cfg:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def test_c4_flag_default_mati_dan_bisa_dinyalakan():
    assert so.build_default_sampler(cfg=Cfg()).depth_reader is None
    s_on = so.build_default_sampler(cfg=Cfg(shadow_depth_enabled=True))
    assert callable(s_on.depth_reader)


def test_c4_depth_reader_nyata_tolak_quote_non_eth_usdg():
    s = so.build_default_sampler(cfg=Cfg(shadow_depth_enabled=True, capital_usd=1000))
    out = s.depth_reader({"token": "0x" + "aa" * 20}, FakeView(),
                         {"pool": "0x" + "bb" * 32, "kind": "v4", "quote_kind": "other"})
    assert "depth_err" in out and "other" in out["depth_err"]


def test_c4_depth_di_skip_bila_jatah_siklus_tinggal_sedikit(tmp_path):
    dipanggil = []

    def dr(it, view, r):
        dipanggil.append(1)
        return {"depth_m2_usd": "1"}

    s = make(tmp_path, depth_reader=dr)
    s.depth_budget_s = 4.0
    s._depth_spent[7] = 5.0                       # 50 % > 40 % -> depth di-skip
    rec = s.sample_now("0x" + "aa" * 20, cycle=7)
    assert dipanggil == [] and rec["depth_err"] == "jatah depth siklus habis"


def test_c4_depth_jalan_bila_jatah_masih_lapang(tmp_path):
    dipanggil = []

    def dr(it, view, r):
        dipanggil.append(1)
        return {"depth_m2_usd": "1"}

    s = make(tmp_path, depth_reader=dr)
    s.depth_budget_s = 4.0
    s._depth_spent[3] = 1.0                       # 10 % < 40 % -> depth jalan
    rec = s.sample_now("0x" + "aa" * 20, cycle=3)
    assert dipanggil == [1] and rec["depth_m2_usd"] == "1"
