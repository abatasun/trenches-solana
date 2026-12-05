# -*- coding: utf-8 -*-
"""C3 — tes kolom on-chain jurnal + migrasi header ATOMIK.

Yang dijaga di sini:
  * 8 kolom on-chain ditambahkan di UJUNG header (aditif, urutan cocok dgn
    shadow_onchain.COLS) dan baris lama di-pad → konsumen DictReader tetap aman;
  * migrasi header ATOMIK: kalau gagal, file lama UTUH (bukan terpotong);
  * baris jurnal SELALU sejajar dgn header (anti 'ragged');
  * hook _c3_sample fail-open & hanya jalan utk posisi terbuka / event BUY-SELL.
NOL jaringan: sampler & RPC di-stub.
"""
import csv

import pytest

from regime import engine, shadow_onchain as so
from regime.base import Event

HDR23 = ("ts,token,symbol,regime,event_kind,price,usd,outcome_pct,msg,"
         "holders_delta,lower_high_count,absorb_bars,retrace_pct,vol_ratio,"
         "mcap_usd,entry_cost_pct,exit_cost_pct,bars_to_mfe,mfe_pct,"
         "executor_regime,holders_at_exit,liq_ratio_exit,vol_ratio_exit")
ROW23 = ("1700000000,0x7eebda046d3c12,SYM,A,BUY,0.001,1000.00,,buy,1,2,3,4,5,"
         "60000,a,b,c,d,A,e,f,g")
TOK = "0x7eebda046d3c1234567890abcdef1234567890ab"

# K99 (14/10): blok aditif ke-2 di ujung (entry_ctx_json, exit_reason) — jumlah
# kolom dihitung dari konstanta engine, bukan angka sihir (tes tak perlu disunting
# tiap kali ada blok kolom aditif baru).
N_ONCHAIN = len(engine.ONCHAIN_COLS)
N_EXIT_META = len(engine.EXIT_META_COLS)
N_LATENCY = len(engine.EXIT_LATENCY_COLS)   # [K163]
N_TAIL = N_ONCHAIN + N_EXIT_META + N_LATENCY
NCOL = 23 + N_TAIL


def write_journal(path, hdr=HDR23, rows=(ROW23,)):
    with open(path, "w", newline="", encoding="utf-8") as f:
        f.write(hdr + "\n")
        for r in rows:
            f.write(r + "\n")


def rows_of(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


class StubSampler:
    """Sampler palsu: catat panggilan, kembalikan kolom tetap."""

    def __init__(self, vals=None, boom=False):
        self.vals = list(vals) if vals is not None else ["0.0026", "+0.0100", "+0.0500",
                                                         "v4", "84613349", "0xababababababababab",
                                                         "OK", "0xpool000000000000000000000000"]
        self.boom = boom
        self.calls = []

    def cols(self, token16, now=None):
        if self.boom:
            raise RuntimeError("sampler rusak")
        return list(self.vals)

    def has_fresh(self, token16, max_age_s=600.0):
        return False

    def sample_now(self, token, symbol=None, pool=None, px_api=None, px_src=None,
                   ev_kind=None, cycle=None):
        if self.boom:
            raise RuntimeError("sampler rusak")
        self.calls.append({"token": token, "pool": pool, "px_api": px_api,
                           "ev_kind": ev_kind, "cycle": cycle})
        return {"verdict": "OK"}


class StubState:
    def __init__(self, pos=None, pool=TOK, px=None):
        self.strategy_pos = pos
        self.shadow_pos = None
        self.pool_address = pool
        self._live_px = px
        self.bars_4h = [[0, 0, 0, 0, 0.0031]]


# ---------------------------------------------------------------- urutan kolom
def test_urutan_kolom_engine_sama_dengan_modul():
    assert tuple(engine.ONCHAIN_COLS) == tuple(so.COLS)
    assert len(so.COLS) == 8


# ------------------------------------------------------------------- migrasi
def test_migrasi_tambah_kolom_onchain_pad_baris_lama(tmp_path, monkeypatch):
    jp = tmp_path / "j.csv"
    ragged = ",".join(["1", "0xaaa", "S", "A", "BUY"] + ["x"] * 15)   # 20 kolom
    write_journal(jp, rows=(ROW23, ragged))
    monkeypatch.setattr(engine, "JOURNAL", jp)
    engine._journal_init()
    rows = rows_of(jp)
    assert len(rows[0]) == NCOL
    assert rows[0][23:23 + N_ONCHAIN] == list(engine.ONCHAIN_COLS)
    assert rows[0][23 + N_ONCHAIN:23 + N_ONCHAIN + len(engine.EXIT_META_COLS)] == list(engine.EXIT_META_COLS)
    assert rows[0][-3:] == list(engine.EXIT_LATENCY_COLS)
    assert all(len(r) == NCOL for r in rows[1:]), [len(r) for r in rows[1:]]
    assert rows[1][:23] == ROW23.split(",")          # nilai lama utuh
    assert rows[1][23:] == [""] * N_TAIL             # kolom baru kosong


def test_migrasi_gagal_tidak_merusak_jurnal(tmp_path, monkeypatch, capsys):
    jp = tmp_path / "j.csv"
    write_journal(jp)
    before = jp.read_bytes()
    monkeypatch.setattr(engine, "JOURNAL", jp)
    monkeypatch.setattr(engine, "_atomic_replace",
                        lambda s, d: (_ for _ in ()).throw(OSError("disk penuh")))
    engine._journal_init()                            # TIDAK boleh melempar
    assert jp.read_bytes() == before                  # file lama utuh
    assert not list(tmp_path.glob("*.tmp*"))
    assert "GAGAL" in capsys.readouterr().out


def test_migrasi_hanya_sekali(tmp_path, monkeypatch):
    jp = tmp_path / "j.csv"
    write_journal(jp)
    monkeypatch.setattr(engine, "JOURNAL", jp)
    engine._journal_init()
    hdr1 = rows_of(jp)[0]
    engine._journal_init()
    assert rows_of(jp)[0] == hdr1                     # tidak dobel kolom


def test_konsumen_dictreader_tahan_kolom_baru(tmp_path, monkeypatch):
    jp = tmp_path / "j.csv"
    write_journal(jp)
    monkeypatch.setattr(engine, "JOURNAL", jp)
    engine._journal_init()
    with open(jp, newline="", encoding="utf-8") as f:
        r = next(csv.DictReader(f))
    assert r["token"] == "0x7eebda046d3c12" and r["event_kind"] == "BUY"
    assert r["onchain_verdict"] == "" and r["px_onchain"] == ""
    assert engine._OPEN_BY_TOKEN.get("0x7eebda046d3c12") == 1   # K6 guard tetap jalan


# ---------------------------------------------------------- tulis baris jurnal
def test_journal_write_tanpa_sampler_tetap_sejajar(tmp_path, monkeypatch):
    jp = tmp_path / "j.csv"
    write_journal(jp)
    monkeypatch.setattr(engine, "JOURNAL", jp)
    monkeypatch.setattr(engine, "_SHADOW_ONCHAIN", None)
    engine._journal_init()
    engine._journal_write(TOK, "SYM", "A", Event(kind="BUY", price=0.001, usd=1000.0,
                                                msg="t", regime="A"))
    rows = rows_of(jp)
    assert len(rows[-1]) == len(rows[0]) == NCOL
    assert rows[-1][23:23 + N_ONCHAIN] == [""] * N_ONCHAIN
    assert rows[-1][23 + N_ONCHAIN:23 + N_ONCHAIN + N_EXIT_META] == ["", "", ""]   # K104: + entry_usd
    assert rows[-1][-N_LATENCY:] == ["", "", ""]                     # K163: + latency


def test_journal_write_isi_kolom_onchain_dari_sampler(tmp_path, monkeypatch):
    jp = tmp_path / "j.csv"
    write_journal(jp)
    monkeypatch.setattr(engine, "JOURNAL", jp)
    engine._journal_init()
    stub = StubSampler()
    monkeypatch.setattr(engine, "_SHADOW_ONCHAIN", stub)
    engine._journal_write(TOK, "SYM", "A", Event(kind="BUY", price=0.001, usd=1000.0,
                                                msg="t", regime="A"))
    row = rows_of(jp)[-1]
    assert len(row) == NCOL
    assert row[23:23 + N_ONCHAIN] == stub.vals
    assert row[9] == ""                               # kolom lain tak bergeser


def test_onchain_cols_fail_open_saat_sampler_rusak(monkeypatch):
    monkeypatch.setattr(engine, "_SHADOW_ONCHAIN", StubSampler(boom=True))
    assert engine._onchain_cols(TOK) == [""] * 8
    monkeypatch.setattr(engine, "_SHADOW_ONCHAIN", None)
    assert engine._onchain_cols(TOK) == [""] * 8


def test_journal_write_sejajar_saat_migrasi_gagal(tmp_path, monkeypatch):
    """Jaring aman: header lama (23) + migrasi gagal → baris ditulis 23, bukan ragged."""
    jp = tmp_path / "j.csv"
    write_journal(jp)
    monkeypatch.setattr(engine, "JOURNAL", jp)
    monkeypatch.setattr(engine, "_atomic_replace",
                        lambda s, d: (_ for _ in ()).throw(OSError("x")))
    engine._journal_init()
    engine._journal_write(TOK, "SYM", "A", Event(kind="BUY", price=0.001, usd=1000.0,
                                                msg="t", regime="A"))
    rows = rows_of(jp)
    assert len(rows[0]) == 23 and len(rows[-1]) == 23


def test_shadow_journal_skema_sinkron(tmp_path, monkeypatch):
    jp, sp = tmp_path / "j.csv", tmp_path / "s.csv"
    write_journal(jp)
    write_journal(sp)
    monkeypatch.setattr(engine, "JOURNAL", jp)
    monkeypatch.setattr(engine, "SHADOW_JOURNAL", sp)
    engine._journal_init()
    engine._shadow_journal_write(TOK, "SYM", "C", Event(kind="BUY", price=0.001,
                                                        usd=1000.0, msg="t", regime="C"))
    rows = rows_of(sp)
    assert "onchain_verdict" in rows[0][-1] or "onchain_verdict" in rows[0]
    assert len(rows[0]) == NCOL and len(rows[-1]) == NCOL, (len(rows[0]), len(rows[-1]))


# ----------------------------------------------------------------- hook engine
def test_c3_sample_dilewati_tanpa_pos_dan_tanpa_event(monkeypatch):
    stub = StubSampler()
    monkeypatch.setattr(engine, "_SHADOW_ONCHAIN", stub)
    st = StubState(pos=None)
    assert engine._c3_sample(TOK, {"symbol": "S"}, st, ev=None, cycle=3) is None
    assert stub.calls == []


def test_c3_sample_jalan_saat_ada_posisi(monkeypatch):
    stub = StubSampler()
    monkeypatch.setattr(engine, "_SHADOW_ONCHAIN", stub)
    st = StubState(pos={"price": 0.001}, px=0.0022)
    engine._c3_sample(TOK, {"symbol": "S"}, st, ev=None, cycle=4)
    assert len(stub.calls) == 1
    assert stub.calls[0]["pool"] == TOK and stub.calls[0]["px_api"] == 0.0022
    assert stub.calls[0]["cycle"] == 4


def test_c3_sample_jalan_saat_event_buy_tanpa_posisi(monkeypatch):
    stub = StubSampler()
    monkeypatch.setattr(engine, "_SHADOW_ONCHAIN", stub)
    st = StubState(pos=None, px=None)
    engine._c3_sample(TOK, {"symbol": "S"}, st,
                      ev=Event(kind="BUY", price=0.001, regime="A", msg="b"), cycle=5)
    assert len(stub.calls) == 1
    assert stub.calls[0]["px_api"] == 0.0031          # fallback bar 4h
    assert stub.calls[0]["ev_kind"] == "BUY"


def test_c3_sample_fail_open_saat_sampler_rusak(monkeypatch):
    monkeypatch.setattr(engine, "_SHADOW_ONCHAIN", StubSampler(boom=True))
    st = StubState(pos={"price": 0.001})
    assert engine._c3_sample(TOK, {"symbol": "S"}, st, cycle=6) is None


def test_c3_sample_skip_tanpa_pool(monkeypatch):
    stub = StubSampler()
    monkeypatch.setattr(engine, "_SHADOW_ONCHAIN", stub)
    engine._c3_sample(TOK, {"symbol": "S"}, StubState(pos={"price": 0.001}, pool=""),
                      cycle=7)
    assert stub.calls == []


HDR30 = HDR23 + "," + ",".join(so.COLS[:-1])
ROW30 = ROW23 + ",0.0026,+0.01,+0.05,v4,84613349,0xab,OK"


def test_journal_init_header_lengkap_dan_berisi_pool(tmp_path, monkeypatch):
    j = tmp_path / "j.csv"
    write_journal(j)
    monkeypatch.setattr(engine, "JOURNAL", j)
    engine._journal_init()
    r = rows_of(j)
    assert len(r[0]) == NCOL and r[0][-7] == "onchain_pool" and r[0][-5] == "exit_reason" and r[0][-1] == "exit_latency_s"
    assert len(r[1]) == NCOL


def test_migrasi_7_ke_8_kolom_onchain(tmp_path, monkeypatch):
    j = tmp_path / "j.csv"
    write_journal(j, HDR30, (ROW30,))
    monkeypatch.setattr(engine, "JOURNAL", j)
    engine._journal_init()
    r = rows_of(j)
    assert len(r[0]) == NCOL and r[0][-7] == "onchain_pool" and r[0][-1] == "exit_latency_s"
    assert r[1][29] == "OK" and r[1][30] == ""
    assert r[1][NCOL - 3:] == ["", "", ""]             # K99+K104: blok exit meta kosong
