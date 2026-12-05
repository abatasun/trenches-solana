# -*- coding: utf-8 -*-
"""Tes monitor realisasi exit (fill vs level trigger) — deterministik, fixture lokal.

Cakupan: klasifikasi aturan, derivasi level (K85 msg vs ev_price_raw), tanda drift
& cost_usd, guard SUSPECT (artefak harga), agregasi, filter jendela, mode --quiet,
integritas jurnal (harga fill K13b), format laporan.
"""
import csv
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import kp4_realisasi as K  # noqa: E402

COLS = ["ts_wib", "kind", "token16", "sym", "regime", "msg", "bar_ts", "bar_h", "bar_l", "bar_c",
        "pos_price", "tp_px", "sl_px", "tp_over_price", "bar_hit_tp", "live_px", "entry_px_used",
        "ev_price", "ev_pct", "ev_usd", "ev_src", "ev_price_raw", "ev_pct_raw", "fill_vs_raw_pct",
        "pool", "liq_usd", "pool_age_h", "bar_src", "flag"]


def _row(ts, msg, ev_price, ev_price_raw="", ev_src="bar", regime="D_MIGRATED", usd="",
         sl_px="", live_px="", kind="EXIT", token16="0xabc123456789ab"):
    r = {c: "" for c in COLS}
    r.update({"ts_wib": ts, "kind": kind, "token16": token16, "sym": "TST",
              "regime": regime, "msg": msg, "ev_price": str(ev_price),
              "ev_price_raw": str(ev_price_raw), "ev_src": ev_src, "ev_usd": str(usd),
              "sl_px": str(sl_px), "live_px": str(live_px)})
    return r


def _write(path, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def _epoch(ts_wib: str) -> int:
    return int(datetime.strptime(ts_wib, "%Y-%m-%d %H:%M:%S").replace(tzinfo=K.WIB).timestamp())


# --- klasifikasi ---
def test_classify_semua_pola():
    assert K.classify("trailing 10% dari peak (exit-only)") == "BAR_TRAIL"
    assert K.classify("TP (exit-only) [fill +24.7% vs label +40.0%]") == "BAR_TP"
    assert K.classify("cut-loss dini 12% (MFE 0%<10% setelah 4 bar) - K50 exit-only") == "BAR_K50"
    assert K.classify("K85 real-time trailing: $0.0003486 < peak $0.000439836 - 20% (intra-bar)") == "K85_TRAIL"
    assert K.classify("K85 real-time SL: live $0.0005 <= SL $0.00065 (intra-bar crash)") == "K85_SL"
    assert K.classify("") == "OTHER"


# --- derivasi level ---
def test_level_k85_trail_dari_msg_peak_dan_pct():
    lvl = K.level_of({"rule": "K85_TRAIL",
                      "msg": "K85 real-time trailing: $0.0003486 < peak $0.000439836 - 20% (intra-bar)"})
    assert abs(lvl - 0.000439836 * 0.80) < 1e-12, lvl


def test_level_k85_sl_pakai_msg_lalu_fallback_kolom():
    lvl = K.level_of({"rule": "K85_SL", "msg": "K85 real-time SL: live $0.5 <= SL $0.6 (intra-bar)",
                      "sl_px": 0.61})
    assert abs(lvl - 0.6) < 1e-12, lvl
    lvl2 = K.level_of({"rule": "K85_SL", "msg": "K85 real-time SL: live $0.5 <= SL (intra-bar)",
                       "sl_px": 0.61})
    assert abs(lvl2 - 0.61) < 1e-12, lvl2


def test_level_bar_pakai_ev_price_raw():
    assert K.level_of({"rule": "BAR_TRAIL", "ev_price_raw": 1.0}) == 1.0
    assert K.level_of({"rule": "BAR_TP", "ev_price_raw": ""}) is None


# --- drift & cost: tanda & nilai ---
def test_drift_dan_cost_bar_path(tmp_path):
    p = tmp_path / "d.csv"
    _write(p, [
        _row("2026-10-12 10:00:00", "trailing 10% dari peak (exit-only)", 0.95, 1.00, usd="100"),
        _row("2026-10-12 10:10:00", "TP (exit-only)", 1.26, 1.40, usd="100"),
        _row("2026-10-12 10:20:00", "cut-loss dini 12% (...)", 0.90, 0.88, usd="100"),
    ])
    rows = K.load_diag(p)
    assert len(rows) == 3
    assert rows[0]["drift_pct"] == -5.0 and rows[0]["cost_usd"] == 5.0    # fill < level -> cash hilang
    assert rows[1]["drift_pct"] == -10.0 and rows[1]["cost_usd"] == 10.0
    assert round(rows[2]["drift_pct"], 2) == 2.27 and rows[2]["cost_usd"] < 0   # fill > level -> windfall
    a = K.agg(rows)
    assert a["n"] == 3 and a["n_ok"] == 3 and a["n_drift"] == 3
    assert a["n_worse"] == 2 and a["n_better"] == 1
    assert round(a["sum_cost"], 2) == round(5.0 + 10.0 + 100 * (1 - 0.90 / 0.88), 2)


def test_k85_trail_drift_nol_saat_fill_di_level(tmp_path):
    p = tmp_path / "d.csv"
    msg = "K85 real-time trailing: $0.0009 < peak $0.001 - 10% (intra-bar)"
    _write(p, [_row("2026-10-12 10:00:00", msg, 0.0009, 0.0009, ev_src="k85_live", usd="10")])
    rows = K.load_diag(p)
    assert rows[0]["rule"] == "K85_TRAIL"
    assert abs(rows[0]["drift_pct"]) < 1e-9, rows[0]


def test_k85_poll_terlambat_terukur(tmp_path):
    """Poll 180s: fill sudah di bawah level nominal -> drift negatif (bukan nol)."""
    p = tmp_path / "d.csv"
    msg = "K85 real-time trailing: $0.0003486 < peak $0.000439836 - 20% (intra-bar)"
    _write(p, [_row("2026-10-12 10:00:00", msg, 0.0003486, 0.0003486, ev_src="k85_live", usd="500")])
    rows = K.load_diag(p)
    assert rows[0]["drift_pct"] < -0.9, rows[0]      # 0,93% di bawah level
    assert rows[0]["cost_usd"] > 4.0, rows[0]        # ~500*0,0093 = 4,65$


def test_guard_suspect_artefak_harga(tmp_path):
    """Rasio fill/level 236x (kelas K92b live-px junk) -> SUSPECT, keluar dari agregat."""
    p = tmp_path / "d.csv"
    _write(p, [
        _row("2026-10-09 12:56:40", "TP (exit-only) [K92b live-px junk 236x -> bar fallback]",
             2.8568683633, 0.0169364585, usd="235154.19"),
        _row("2026-10-12 10:00:00", "trailing 10% dari peak (exit-only)", 0.95, 1.00, usd="100"),
    ])
    rows = K.load_diag(p)
    assert rows[0]["suspect"] is True and rows[1]["suspect"] is False
    a = K.agg(rows)
    assert a["n"] == 2 and a["n_ok"] == 1 and a["n_suspect"] == 1
    assert a["sum_cost"] == 5.0                     # artefak 235k TIDAK ikut terhitung
    txt = K.build_report(rows)
    assert "SUSPECT dikeluarkan dari agregat: 1 baris" in txt


# --- filter jendela + non-EXIT diabaikan ---
def test_filter_since_dan_kind(tmp_path):
    p = tmp_path / "d.csv"
    _write(p, [
        _row("2026-10-12 09:00:00", "trailing 10% dari peak (exit-only)", 1.0, 1.0),
        _row("2026-10-12 11:00:00", "trailing 10% dari peak (exit-only)", 1.0, 1.0),
        _row("2026-10-12 11:30:00", "ENTRY", 1.0, "", kind="ENTRY"),
    ])
    since = datetime.strptime("2026-10-12 10:00:00", "%Y-%m-%d %H:%M:%S").replace(tzinfo=K.WIB)
    rows = K.load_diag(p, since=since)
    assert len(rows) == 1 and rows[0]["ts_s"].startswith("2026-10-12 11"), rows


# --- label trail utk cek deployment ---
def test_trail_label_tertangkap():
    assert K._trail_label("trailing 10% dari peak (exit-only)") == "10%"
    assert K._trail_label("K85 real-time trailing: $0.9 < peak $1 - 15% (intra-bar)") == "15%"
    assert K._trail_label("TP (exit-only)") == ""


# --- laporan memuat komponen penting ---
def test_laporan_memuat_verdict_dan_sampel_kecil(tmp_path):
    p = tmp_path / "d.csv"
    _write(p, [_row("2026-10-12 10:00:00", "trailing 10% dari peak (exit-only)", 0.9, 1.0)])
    txt = K.build_report(K.load_diag(p))
    for token in ("SEMUA EXIT", "BAR_TRAIL", "VERDICT", "SAMPEL KECIL", "label trail: 10%=1"):
        assert token in txt, token


# --- integritas jurnal (harga fill K13b benar-benar tercatat) ---
def test_cek_jurnal_cocok_dan_beda(tmp_path):
    d, j = tmp_path / "d.csv", tmp_path / "j.csv"
    _write(d, [_row("2026-10-12 10:00:00", "trailing 10% dari peak (exit-only)", 0.95, 1.0)])
    rows = K.load_diag(d)
    with open(j, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["ts", "token", "symbol", "regime", "event_kind", "price", "usd"])
        w.writeheader()
        w.writerow({"ts": str(_epoch("2026-10-12 10:00:30")), "token": "0xabc123456789ab",
                    "symbol": "TST", "regime": "D_MIGRATED", "event_kind": "SELL", "price": "0.95", "usd": "100"})
        w.writerow({"ts": "1", "token": "0xabc123456789ab", "symbol": "TST", "regime": "D_MIGRATED",
                    "event_kind": "BUY", "price": "1.00", "usd": "100"})   # BUY diabaikan
    assert "cocok 1/1" in K.journal_fill_check(rows, j)
    # SELL jurnal harga beda -> terhitung 'beda'
    with open(j, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["ts", "token", "symbol", "regime", "event_kind", "price", "usd"])
        w.writeheader()
        w.writerow({"ts": str(_epoch("2026-10-12 10:00:30")), "token": "0xabc123456789ab",
                    "symbol": "TST", "regime": "D_MIGRATED", "event_kind": "SELL", "price": "0.97", "usd": "100"})
    assert "beda" in K.journal_fill_check(rows, j)


# --- mode --quiet: diam total bila tak ada data ---
def test_quiet_diam_saat_kosong(tmp_path, capsys):
    p = tmp_path / "kosong.csv"
    _write(p, [])
    assert K.main(["--diag", str(p), "--quiet", "--no-journal"]) == 0
    assert capsys.readouterr().out == ""


def test_main_json_dan_state(tmp_path, capsys):
    p, js, stt = tmp_path / "d.csv", tmp_path / "out.json", tmp_path / "state.json"
    _write(p, [_row("2026-10-12 10:00:00", "trailing 10% dari peak (exit-only)", 0.9, 1.0, usd="50")])
    assert K.main(["--diag", str(p), "--no-journal", "--json", str(js), "--state", str(stt),
                   "--write-state"]) == 0
    assert "SEMUA EXIT" in capsys.readouterr().out
    d = json.loads(js.read_text(encoding="utf-8"))
    assert d["n_rows"] == 1 and d["all"]["n_drift"] == 1 and "BAR_TRAIL" in d["by_rule"]
    assert "last_ts" in json.loads(stt.read_text(encoding="utf-8"))


def test_state_dipakai_sebagai_since(tmp_path, capsys):
    """Mode cron: jendela = baris SETELAH run terakhir (state last_ts)."""
    p, stt = tmp_path / "d.csv", tmp_path / "state.json"
    _write(p, [_row("2026-10-12 10:00:00", "trailing 10% dari peak (exit-only)", 0.9, 1.0),
               _row("2026-10-12 12:00:00", "trailing 10% dari peak (exit-only)", 0.9, 1.0)])
    # state 11:00 -> hanya baris 12:00 yang masuk
    stt.write_text(json.dumps({"last_ts": _epoch("2026-10-12 11:00:00")}), encoding="utf-8")
    assert K.main(["--diag", str(p), "--no-journal", "--state", str(stt)]) == 0
    out = capsys.readouterr().out
    assert "SEMUA EXIT" in out, out
    assert "n=  1" in out, out
    # state 13:00 -> tak ada baris -> --quiet diam total
    stt.write_text(json.dumps({"last_ts": _epoch("2026-10-12 13:00:00")}), encoding="utf-8")
    assert K.main(["--diag", str(p), "--no-journal", "--quiet", "--state", str(stt)]) == 0
    assert capsys.readouterr().out == ""


def test_write_state_mencatat_waktu_kini(tmp_path):
    p, stt = tmp_path / "d.csv", tmp_path / "state.json"
    _write(p, [_row("2026-10-12 10:00:00", "trailing 10% dari peak (exit-only)", 0.9, 1.0)])
    K.main(["--diag", str(p), "--no-journal", "--state", str(stt), "--write-state"])
    d = json.loads(stt.read_text(encoding="utf-8"))
    assert abs(float(d["last_ts"]) - datetime.now(K.WIB).timestamp()) < 60


def test_min_n_menahan_batch_kecil_tanpa_tulis_state(tmp_path, capsys):
    """Cron: batch < min-n -> diam DAN state tidak ditulis (baris ikut run berikutnya)."""
    p, stt = tmp_path / "d.csv", tmp_path / "st.json"
    _write(p, [_row("2026-10-12 10:00:00", "trailing 10% dari peak (exit-only)", 0.9, 1.0)])
    rc = K.main(["--diag", str(p), "--no-journal", "--quiet", "--min-n", "3",
                 "--state", str(stt), "--write-state"])
    assert rc == 0 and capsys.readouterr().out == "" and not stt.exists()
    # batch cukup -> lapor + state ditulis
    _write(p, [_row("2026-10-12 10:00:00", "trailing 10% dari peak (exit-only)", 0.9, 1.0),
               _row("2026-10-12 11:00:00", "trailing 10% dari peak (exit-only)", 0.9, 1.0),
               _row("2026-10-12 12:00:00", "trailing 10% dari peak (exit-only)", 0.9, 1.0)])
    assert K.main(["--diag", str(p), "--no-journal", "--quiet", "--min-n", "3",
                   "--state", str(stt), "--write-state"]) == 0
    assert "SEMUA EXIT" in capsys.readouterr().out and stt.exists()


def test_wrapper_cron_import_bersih():
    import importlib.util
    wp = os.path.join(os.path.dirname(__file__), "..", "tools", "kp4_realisasi_cron.py")
    spec = importlib.util.spec_from_file_location("kp4_cron_w", wp)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)          # tak boleh eksekusi main() saat import
    assert mod.MIN_N == 5 and callable(mod.main)
