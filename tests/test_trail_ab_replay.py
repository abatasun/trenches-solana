"""Tes A/B replay: trail (P2) + cut-loss (P2b) pada path sintetis deterministik.

Cakupan: sim trail, TP cap, anti-lookahead, sign_test, build+sidecar+split,
sim_cut (level vs close), cut OFF, gate MFE, umur minimum bar, freeze round-trip.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import trail_ab_replay as T  # noqa: E402

T0 = 1790000000


def test_sim_trail15_lebih_baik_dari_20_pada_path_sama():
    # entry 1.0 -> peak 1.50 -> retrace 17% (low 1.24, di antara lvl 15%=1.275 dan 20%=1.20)
    # 15% kena di 1.275 (+27,5%); 20% tak kena -> exit di close terakhir 1.22 (+22%)
    bars = [
        [T0, 1.00, 1.10, 1.00, 1.05, 100],
        [T0 + 14400, 1.05, 1.50, 1.40, 1.48, 100],
        [T0 + 28800, 1.48, 1.49, 1.24, 1.25, 100],
        [T0 + 43200, 1.25, 1.26, 1.21, 1.22, 100],
    ]
    a15 = T.sim(bars, 1.0, 0.15, None)
    a20 = T.sim(bars, 1.0, 0.20, None)
    assert abs(a15 - 27.5) < 1e-6, a15           # 1.50*0.85 = 1.275 -> +27,5%
    assert abs(a20 - 22.0) < 1e-6, a20           # 20% tak kena; exit di close terakhir 1.22 -> +22%
    assert a15 > a20


def test_tp_cap_memangkas_keduanya():
    bars = [[T0, 1.0, 1.45, 0.99, 1.4, 10], [T0 + 14400, 1.4, 1.6, 1.3, 1.35, 10]]
    assert T.sim(bars, 1.0, 0.15, 0.40) == 40.0
    assert T.sim(bars, 1.0, 0.20, 0.40) == 40.0


def test_tanpa_lookahead_bar_sebelum_entry_dibuang():
    bars = [[T0 - 14400, 5.0, 9.0, 5.0, 8.0, 1], [T0, 1.0, 1.1, 0.99, 1.0, 1]]
    assert T.sim([b for b in bars if b[0] >= T0], 1.0, 0.15, None) == 0.0


def test_sign_test():
    assert T.sign_test(11, 3) < 0.05      # 0.0287 satu sisi
    assert T.sign_test(1, 1) == 0.75      # (C(2,1)+C(2,2))/4


# --- fixture P2b: MFE tak pernah >=10% -> kandidat cut-loss dini ---------------
CUT_BARS = [
    [T0, 1.00, 1.02, 0.99, 1.00, 10],          # MFE 2% ; high 1.02
    [T0 + 14400, 1.00, 1.01, 0.87, 0.88, 10],  # low 0.87 <= 0.88 (=ep*0.88)
    [T0 + 28800, 0.88, 0.90, 0.60, 0.65, 10],  # kalau belum keluar: SL -20 / trail
]


def test_sim_cut_dini_fill_di_level_saat_ini_live():
    # i=2, MFE 2%<10% -> level 0.88 tersentuh (low 0.87) -> exit tepat di level = -12%
    assert T.sim_cut(CUT_BARS, 1.0, 12.0, 2, 10.0, 15.0, -20.0, 40.0, "level") == -12.0


def test_sim_cut_fill_close_lebih_buruk_batas_latensi():
    # latensi 1 bar: isi di close 0.88 -> -12,0% (kebetulan sama); ganti close 0.865 -> -13,5%
    b = [CUT_BARS[0], [T0 + 14400, 1.00, 1.01, 0.87, 0.865, 10]]
    assert abs(T.sim_cut(b, 1.0, 12.0, 2, 10.0, 15.0, -20.0, 40.0, "close") - (-13.5)) < 1e-9
    assert T.sim_cut(b, 1.0, 12.0, 2, 10.0, 15.0, -20.0, 40.0, "level") == -12.0


def test_cut_off_jatuh_ke_sl():
    # tanpa cut: trail tak kena (close selalu > peak*0.85), bar3 low 0.60 <= SL -20% (0.80) -> -20%
    bars = [[T0, 1.00, 1.02, 0.99, 1.00, 10],
            [T0 + 14400, 1.00, 1.01, 0.87, 0.88, 10],
            [T0 + 28800, 0.88, 0.88, 0.60, 0.88, 10]]
    assert T.sim_cut(bars, 1.0, 0.0, 2, 10.0, 15.0, -20.0, 40.0, "level") == -20.0
    assert T.sim_cut(bars, 1.0, 12.0, 2, 10.0, 15.0, -20.0, 40.0, "level") == -12.0


def test_cut_dilewati_bila_mfe_sudah_10_persen():
    bars = [[T0, 1.0, 1.15, 0.99, 1.10, 10],        # MFE 15% (>=10) di bar 1
            [T0 + 14400, 1.10, 1.12, 0.85, 0.90, 10]]   # low 0.85 tak memicu cut
    # trail: peak 1.15 -> 0.9775; close 0.90 < 0.9775 -> exit di close = -10,0%
    assert abs(T.sim_cut(bars, 1.0, 12.0, 2, 10.0, 15.0, None, 40.0, "level") + 10.0) < 1e-9


def test_cut_hanya_mulai_dari_bar_ke_cut_bars():
    bars = [[T0, 1.0, 1.01, 0.80, 1.00, 10],          # low 0.80 tembus, tapi i=1 < 2 -> skip
            [T0 + 14400, 1.00, 1.01, 0.87, 0.88, 10]]  # i=2 -> cut di -12%
    assert T.sim_cut(bars, 1.0, 12.0, 2, 10.0, None, None, 40.0, "level") == -12.0


def test_arm_mode_cutloss_dan_trail_menghasilkan_pasangan():
    bars = CUT_BARS
    a, b = T.arm(bars, 1.0, "cutloss", (12.0, 2, 10.0, 15.0, -20.0),
                 (0.0, 2, 10.0, 15.0, -20.0), None, "level")
    assert abs(a + 12.0) < 1e-9 and b == -35.0   # cut 12% kena; OFF -> trail 15% di close 0.65
    ta, tb = T.arm(bars, 1.0, "trail", (15.0,), (20.0,), None, "level")
    # peak 1.02: trail 15% = 0.867 (kena bar3, low 0.60) -> -13,3% ; trail 20% = 0.816 -> -18,4%
    assert abs(ta + 13.3) < 1e-9 and abs(tb + 18.4) < 1e-9 and ta > tb


def test_build_pakai_sidecar_dan_split(tmp_path):
    j = tmp_path / "j.csv"
    j.write_text(
        "ts,token,symbol,regime,event_kind,price,usd,msg\n"
        f"{T0},0xabcdef0123456789,AAA,C_POSTPUMP,BUY,$1.0,0,\n"
        f"{T0 + 43200},0xabcdef0123456789,AAA,C_POSTPUMP,SELL,$1.25,250,trailing 15% dari peak\n",
        encoding="utf-8-sig")
    sd = tmp_path / "state"
    sd.mkdir()
    (sd / "0xabcdef0123456789.json").write_text(json.dumps({"bars_4h": [
        [T0, 1.00, 1.10, 1.00, 1.05, 1],
        [T0 + 14400, 1.05, 1.50, 1.40, 1.48, 1],
        [T0 + 28800, 1.48, 1.49, 1.24, 1.25, 1],
        [T0 + 43200, 1.25, 1.26, 1.21, 1.22, 1],
    ]}), encoding="utf-8")
    pairs, skip = T.build(str(j), str(sd / "*.json"), T0 + 1, False)
    assert len(pairs) == 1 and skip == {}
    p = pairs[0]
    assert p["actual"] == 25.0 and p["ep"] == 1.0 and p["nb"] == 4 and p["w"] == "Okt"   # split_ts=T0+1
    psep, _ = T.build(str(j), str(sd / "*.json"), T0 + 99999, False)
    assert psep[0]["w"] == "Sep"                                                        # split lewat SELL
    a, b = T.arm(p["bars"], p["ep"], "trail", (15.0,), (20.0,), None, "level")
    assert a > b                            # 15% menang di path sama


def test_freeze_roundtrip(tmp_path):
    j = tmp_path / "j.csv"
    j.write_text(
        "ts,token,symbol,regime,event_kind,price,usd,msg\n"
        f"{T0},0xabcdef0123456789,AAA,D_MIGRATED,BUY,$1.0,0,\n"
        f"{T0 + 14400},0xabcdef0123456789,AAA,D_MIGRATED,SELL,$0.85,-150,cut-loss dini 12% (MFE 0%<10% setelah 2 bar)\n",
        encoding="utf-8-sig")
    sd = tmp_path / "state"
    sd.mkdir()
    (sd / "0xabcdef0123456789.json").write_text(json.dumps({"bars_4h": CUT_BARS}), encoding="utf-8")
    pairs, skip = T.build(str(j), str(sd / "*.json"), T0 + 1, False)
    assert len(pairs) == 1 and pairs[0]["tag"] == "cut"
    fp = tmp_path / "f.json"
    json.dump(dict(meta=dict(created="2026-10-09 00:00:00", split="2026-10-01", n_pairs=1),
                   skip=skip, pairs=pairs), open(fp, "w", encoding="utf-8"))
    p2, s2, meta = T.load_freeze(str(fp))
    assert p2 == pairs and s2 == skip and meta["split"] == "2026-10-01"


# ---------- [K211 30/11] mode ladder: TP parsial 10/18/30 vs trail murni ----------

LAD_BARS = [
    # [ts, open, high, low, close, vol] — entry 1.00
    [T0,            1.00, 1.12, 0.99, 1.08, 10],   # bar1: high 1.12 → rung 10% (1.10) kena
    [T0 + 14400,    1.08, 1.19, 1.05, 1.15, 10],   # bar2: high 1.19 → rung 18% (1.18) kena
    [T0 + 28800,    1.15, 1.32, 1.14, 1.30, 10],   # bar3: high 1.32 → rung 30% (1.30) kena; peak 1.32
    [T0 + 43200,    1.30, 1.31, 1.05, 1.07, 10],   # bar4: low 1.05 < trail-15% lvl 1.122 → sisa exit +5%
]


def test_ladder_semua_rung_kena_dan_sisa_trail():
    a = T.sim_ladder(LAD_BARS, 1.0, [10, 18, 30], [0.4, 0.3, 0.3], 15.0, -20.0)
    # bar1 rung 10% (40%), bar2 rung 18% (30%), bar3 rung 30% (30%) → sold=1.0,
    # tak ada sisa → total = 0.4*10 + 0.3*18 + 0.3*30 = 4.0+5.4+9.0 = 18.4
    assert abs(a - 18.4) < 1e-6, a


def test_ladder_tanpa_rung_persis_envelope_trail_murni():
    """Beda tunggal: tps=[] harus sama dgn kontrol trail (check-first)."""
    b_ladder = T.sim_ladder(LAD_BARS, 1.0, [], [], 15.0, -20.0)
    # trail check-first dari peak=ep: bar1 lvl 0.85 tak kena (low 0.99); peak 1.12;
    # bar2 lvl 0.952 tak kena; peak 1.19; bar3 lvl 1.0115 tak kena; peak 1.32;
    # bar4 lvl 1.122 kena (low 1.05) → +12.2%
    assert abs(b_ladder - 12.2) < 1e-9, b_ladder


def test_ladder_sl_kena_setelah_rung_pertama():
    bars = [
        [T0,          1.00, 1.12, 0.99, 1.05, 10],  # rung 10% jual 40%
        [T0 + 14400,  1.05, 1.06, 0.75, 0.80, 10],  # low 0.75 ≤ SL -20% (0.80) → sisa -20%
    ]
    # trail 35% = lebih longgar dr SL → trail tak menyala, SL yang fire (beda tunggal jalur)
    a = T.sim_ladder(bars, 1.0, [10], [0.4], 35.0, -20.0)
    assert abs(a - (0.4 * 10 + 0.6 * -20.0)) < 1e-6, a
    # kontrol: trail 15% (lebih ketat dr SL) → trail fire dulu di lvl 0.952 (bar2, peak 1.12)
    a2 = T.sim_ladder(bars, 1.0, [10], [0.4], 15.0, -20.0)
    assert abs(a2 - (0.4 * 10 + 0.6 * -4.8)) < 1e-6, a2


def test_ladder_tidak_kena_apapun_exit_close_terakhir():
    bars = [[T0, 1.0, 1.05, 0.95, 1.02, 10], [T0 + 14400, 1.02, 1.06, 0.98, 1.04, 10]]
    a = T.sim_ladder(bars, 1.0, [10, 18, 30], [0.4, 0.3, 0.3], 15.0, -20.0)
    assert abs(a - 4.0) < 1e-9, a  # sisa 100% exit di close terakhir +4%


def test_arm_ladder_a_vs_b():
    ra, rb = T.arm(LAD_BARS, 1.0, "ladder",
                   ([10, 18, 30], [0.4, 0.3, 0.3], 15.0, -20.0),
                   ([], [], 15.0, -20.0), None, "level")
    assert ra > rb  # ladder mengunci profit di path naik-lalu-banting ini
    assert abs(rb - 12.2) < 1e-9
