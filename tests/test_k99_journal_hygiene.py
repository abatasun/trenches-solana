# -*- coding: utf-8 -*-
"""K99 (14/10) — higiene jurnal: label mesin exit + snapshot ctx entry.

Latar (dari file, bukan ingatan):
  * `logs/regime_journal.csv` 19.655 baris; 343 dari 395 baris ber-label "TP"
    (pra-K-P4 13/10 22:47) realisasinya <20% — label manusia "TP +40%" menyesatkan
    kalau dipakai untuk mengelompokkan trade (kasus 14/10: bucket `ec` salah karena
    waktu keputusan dipakai ts SELL, bukan entry).
  * Kolom ctx (`lower_high_count`/`absorb_bars`/`retrace_pct`) kosong 93% dan
    tetap 94% di era terbaru → baris SELL tidak membawa kondisi ENTRY.

Yang dijaga tes ini: fungsi murni `regime.labels`, snapshot entry di pos, kolom
aditif `entry_ctx_json` + `exit_reason` di ujung jurnal (baris tetap sejajar).
NOL jaringan.
"""
import csv
import json

import pytest

from regime import engine
from regime.base import Event, OpenPosition
from regime import labels as L


# ------------------------------------------------------------------ label mesin
@pytest.mark.parametrize("msg,want", [
    ("TP +40% [fill +0.4% vs label +40.0%]", L.TP),
    ("TP (exit-only) +120%", L.TP),
    ("SL -20% (exit-only)", L.SL),
    ("SL -20% → keluar", L.SL),
    ("K85 real-time SL -20% di luar bar", L.SL_LIVE),
    ("K85 real-time trailing 15% dari peak (K30)", L.TRAIL_LIVE),
    ("trailing 15% dari peak (K30)", L.TRAIL),
    ("cut-loss dini 12% (MFE 0% dari entry)", L.CUT_EARLY),
    ("timeout 24 bar (exit-only)", L.TIME),
    ("[SHADOW C] TP +40%", L.TP),
    ("[FIX55] TP +40%", L.TP),
    ("", ""),
    ("harga tak dikenal", L.OTHER),
])
def test_classify_exit_reason(msg, want):
    assert L.classify_exit_reason(msg) == want


@pytest.mark.parametrize("msg,want", [
    ("TP +40% [fill +0.4% vs label +40.0%]", 40.0),
    ("K85 real-time trailing 15% dari peak (K30)", 15.0),
    ("cut-loss dini 12,5% (MFE 0%)", 12.5),      # koma desimal (locale ID)
    ("TP (exit-only)", None),                     # label tanpa level nominal
    ("", None),
    # K99b: angka diambil dekat kata kunci, bukan '%' pertama di string
    ("[K45] MFE 0% dari entry → cut-loss dini 12%", 12.0),
    ("[FIX54c 06/10] SL -35%", 35.0),
    ("SL -20% [fill -69.1% vs label -20.0%]", 20.0),
])
def test_nominal_label_pct(msg, want):
    assert L.nominal_label_pct(msg) == want


def test_label_gap_dan_misleading():
    assert L.label_gap_pp(1.1, 40.0) == -38.9        # TP +40% tapi fill +1,1%
    assert L.is_misleading(1.1, 40.0, code=L.TP) is True
    assert L.is_misleading(39.0, 40.0, code=L.TP) is False
    assert L.label_gap_pp(None, 40.0) is None
    assert L.is_misleading(1.0, None) is False        # tanpa label → bukan misleading
    # TRAIL nominal = parameter aturan → tidak pernah dihitung menyesatkan
    assert L.is_misleading(-9.0, 15.0, code=L.TRAIL) is False
    # [K133 04/11] TP_LIVE ikut LEVEL_CODES (nominal = level, gap bermakna)
    assert set(L.LEVEL_CODES) == {L.TP, L.SL, L.SL_LIVE, L.TP_LIVE, L.CUT_EARLY}


# ------------------------------------------------------------- snapshot entry
def test_entry_ctx_snapshot_hanya_kunci_bernilai():
    snap = engine.entry_ctx_snapshot({
        "mcap_usd": 123456.789, "retrace_pct": 12.5, "lower_high_count": 2,
        "absorb_bars": None, "vol_ratio": "", "gate": "K89", "holders_delta": 7,
    })
    assert snap == {"mcap_usd": 123456.789, "retrace_pct": 12.5,
                    "lower_high_count": 2, "gate": "K89", "holders_delta": 7}
    assert "absorb_bars" not in snap and "vol_ratio" not in snap   # jujur kosong


def test_entry_ctx_snapshot_bulatkan_float_dan_bool_tetap():
    snap = engine.entry_ctx_snapshot({"mcap_usd": 1 / 3, "est_price_impact_pct": True})
    assert snap["mcap_usd"] == round(1 / 3, 4)
    assert snap["est_price_impact_pct"] is True


def test_set_entry_ctx_sekali_saja_dan_aman_pos_none():
    pos = OpenPosition(price=0.001, ts=1.0)
    engine.set_entry_ctx(pos, {"mcap_usd": 100.0})
    first = dict(pos.entry_ctx)
    engine.set_entry_ctx(pos, {"mcap_usd": 999.0})     # tidak boleh menimpa
    assert pos.entry_ctx == first == {"mcap_usd": 100.0}
    engine.set_entry_ctx(None, {"mcap_usd": 1.0})      # no-op, tidak melempar


def test_entry_ctx_json_dari_pos_dan_dari_dict_state():
    pos = OpenPosition(price=0.001, ts=1.0)
    pos.entry_ctx = {"mcap_usd": 1000.0, "retrace_pct": 3.25}
    assert json.loads(engine.exit_entry_ctx_json(pos))["mcap_usd"] == 1000.0
    assert json.loads(engine._entry_ctx_json_of(pos))["retrace_pct"] == 3.25
    # dict pos (bentuk st.strategy_pos / _pos_pre_d)
    d = {"entry_ctx": {"mcap_usd": 500.0}}
    assert json.loads(engine._entry_ctx_json_of(d))["mcap_usd"] == 500.0
    assert engine._entry_ctx_json_of({}) == ""
    assert engine._entry_ctx_json_of(None) == ""
    assert engine._entry_ctx_json_of(OpenPosition(price=1.0, ts=1.0)) == ""


# ------------------------------------------------------- jurnal ujung ke ujung
def _rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


def test_kolom_baru_di_ujung_dan_baris_sejajar(tmp_path, monkeypatch):
    j = tmp_path / "j.csv"
    monkeypatch.setattr(engine, "JOURNAL", j)
    monkeypatch.setattr(engine, "_SHADOW_ONCHAIN", None)
    engine._journal_init()
    hdr = _rows(j)[0]
    assert hdr[-6:-3] == ["entry_ctx_json", "exit_reason", "entry_usd"]  # K104
    assert hdr[-3:] == ["exit_trigger_ts", "exit_confirm_ts", "exit_latency_s"]  # K163
    assert hdr[-14:-6] == list(engine.ONCHAIN_COLS)    # blok C3 tidak bergeser (K163 +3 ekor)

    pos = OpenPosition(price=0.001, ts=1.0)
    engine.set_entry_ctx(pos, {"mcap_usd": 123456.0, "retrace_pct": 4.5,
                               "lower_high_count": 2})
    ev_buy = Event(kind="BUY", price=0.001, usd=1000.0, msg="entry", regime="C_POSTPUMP")
    ev_sell = Event(kind="SELL", price=0.00101, usd=1.0, outcome_pct=1.1,
                    msg="TP +40% [fill +1.1% vs label +40.0%]", regime="C_POSTPUMP")
    engine._journal_write("0xabc", "TOK", "C_POSTPUMP", ev_buy, ctx={})
    engine._journal_write("0xabc", "TOK", "C_POSTPUMP", ev_sell,
                          ctx={"entry_cost_pct": 0.9,
                               "entry_ctx_json": engine._entry_ctx_json_of(pos)})
    rows = _rows(j)
    assert all(len(r) == len(rows[0]) for r in rows)   # anti baris ragged
    buy, sell = rows[1], rows[2]
    assert buy[-3] == "" and buy[-2] == "" and buy[-1] == ""   # BUY: tidak ada label exit
    assert sell[-1] == ""                              # K104: BUY/SELL tanpa ctx entry_usd
    assert sell[-5] == L.TP                            # label MESIN (K163: reason di -5)
    snap = json.loads(sell[-6])
    assert snap["mcap_usd"] == 123456.0 and snap["lower_high_count"] == 2
    # gap label mesin: TP +40% vs realisasi +1,1%
    assert L.label_gap_pp(float(sell[7]), L.nominal_label_pct(sell[8])) == -38.9


def test_shadow_journal_ikut_punya_kolom_k99(tmp_path, monkeypatch):
    j, sp = tmp_path / "j.csv", tmp_path / "s.csv"
    monkeypatch.setattr(engine, "JOURNAL", j)
    monkeypatch.setattr(engine, "SHADOW_JOURNAL", sp)
    engine._journal_init()
    with open(sp, "w", newline="", encoding="utf-8") as f:
        f.write(",".join(_rows(j)[0]) + "\n")
    ev = Event(kind="SELL", price=0.002, usd=1.0, outcome_pct=1.2,
               msg="TP +40%", regime="C_POSTPUMP")
    engine._shadow_journal_write("0xabc", "TOK", "C_POSTPUMP", ev,
                                 ctx={"entry_ctx_json": '{"mcap_usd":10.0}'})
    rows = _rows(sp)
    assert rows[0][-6:-3] == ["entry_ctx_json", "exit_reason", "entry_usd"]
    assert rows[0][-3:] == ["exit_trigger_ts", "exit_confirm_ts", "exit_latency_s"]
    assert rows[-1][-5] == L.TP          # prefiks "[SHADOW C] " dibuang sebelum klasifikasi (K163 +3 ekor)
    assert json.loads(rows[-1][-6])["mcap_usd"] == 10.0
