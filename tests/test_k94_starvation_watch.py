# -*- coding: utf-8 -*-
"""K94 (05/10) — watchdog starvasi lane D_MIGRATED (nempel di cycle engine).

LATAR: lane D nol entry 18 hari TANPA alarm. Akarnya `pool_created_ts` kosong
(Gecko 429 → fallback DexScreener tanpa created) → `age_s()=None` → `migrated`
tak pernah True. Fix K93 mengisi umurnya; K94 = jaringnya, supaya kelas
kegagalan yang sama tidak pernah lagi senyap.

Desain yang diuji di sini:
  • 0 proses/jadwal baru — fungsi murni yang dipanggil dari cycle engine.
  • starvasi = (0 BUY D dlm jendela & ADA kandidat umur>72j) ATAU cov < 50%.
  • rate-limit 1x/hari per episode; sehat → marker di-reset.
  • warmup (umur proses & jumlah cycle) supaya restart tidak langsung alarm.
  • fail-open: journal/marker rusak tidak boleh bikin exception.

Semua fixture deterministik: tanpa network, tanpa state produksi.
"""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import regime.engine as engine

DAY = 86400.0
NOW = time.time()
READY_UP = engine.K94_WARMUP_S + 60          # sudah lewat warmup
CYCLES = engine.K94_MIN_CYCLE + 2            # sudah lewat ambang cycle
JHEAD = ("ts,token,symbol,regime,event_kind,price,usd,outcome_pct,msg\r\n")


def _state_dir(tmp: Path, created: dict) -> Path:
    """Bikin dir state: {token: pool_created_ts|None}."""
    d = tmp / "regime_state"
    d.mkdir(parents=True, exist_ok=True)
    for tok, cts in created.items():
        (d / f"{tok}.json").write_text(
            json.dumps({"token": tok, "pool_created_ts": cts,
                        "migrated": bool(cts and NOW - cts > 3 * DAY)}),
            encoding="utf-8")
    return d


def _journal(tmp: Path, rows) -> Path:
    """rows = [(ts, regime, event_kind)].

    10/10: ditulis dgn BOM (utf-8-sig) supaya fixture = PRODUKSI. Sebelum ini
    semua fixture tanpa BOM → bug d_buy=0 di _k94_stats lolos 5 hari.
    """
    p = tmp / "regime_journal.csv"
    body = "".join(
        f"{ts},{tok},{sym},{reg},{kind},0.0,0.0,,\r\n"
        for (ts, reg, kind), (tok, sym) in
        zip(rows, [("0xaa", "AAA")] * len(rows)))
    p.write_text(JHEAD + body, encoding="utf-8-sig")
    return p


def _marker(tmp: Path, last_check=None, last_alert=None) -> Path:
    p = tmp / "k94.json"
    d = {}
    if last_check is not None:
        d["last_check"] = last_check
    if last_alert is not None:
        d["last_alert"] = last_alert
    if d:
        p.write_text(json.dumps(d), encoding="utf-8")
    return p


def _tick(tmp, *, tokens, created=None, rows=(), marker=None, cycle=CYCLES,
          uptime=READY_UP):
    """Jalankan satu tick K94 dgn fixture; return (teks_alert|None, list_tg)."""
    sent = []
    txt = engine._k94_tick(
        cycle, NOW - uptime,
        tokens=tokens,
        state_dir=_state_dir(tmp, created if created is not None else {}),
        journal=_journal(tmp, rows),
        marker=marker if marker is not None else _marker(tmp),
        tg=sent.append)
    return txt, sent


# ── 1. inti: D nol + ada kandidat umur>72j → ALERT ───────────────────────────
def test_alert_when_d_zero_and_candidates_exist(tmp_path):
    toks = ["0xa", "0xb", "0xc"]
    created = {t: NOW - 100 * DAY for t in toks}     # umur 100 hari → kandidat D
    # journal: BUY terakhir 20 hari lalu (di luar jendela 7 hari)
    txt, sent = _tick(tmp_path, tokens=toks, created=created,
                      rows=[(NOW - 20 * DAY, "D_MIGRATED", "BUY"),
                            (NOW - DAY, "C_POSTPUMP", "BUY")])
    assert txt is not None and len(sent) == 1
    assert "LANE D STARVASI" in txt
    assert "BUY D_MIGRATED 7 hari: 0" in txt
    assert "coverage pool_created_ts: 3/3" in txt
    assert "kandidat umur>72j (siap jadi D): 3" in txt


# ── 2. rate-limit: episode sama maks 1x/24 jam ──────────────────────────────
def test_no_repeat_same_episode_within_24h(tmp_path):
    toks = ["0xa"]
    created = {t: NOW - 100 * DAY for t in toks}
    mk = _marker(tmp_path, last_check=NOW - 1000, last_alert=NOW - 3600)
    txt, sent = _tick(tmp_path, tokens=toks, created=created, rows=[], marker=mk)
    assert txt is None and sent == []


# ── 3. sehat: ada BUY D dlm jendela & coverage 100% → senyap ────────────────
def test_no_alert_when_healthy(tmp_path):
    toks = ["0xa", "0xb"]
    created = {t: NOW - 100 * DAY for t in toks}
    txt, sent = _tick(tmp_path, tokens=toks, created=created,
                      rows=[(NOW - 2 * DAY, "D_MIGRATED", "BUY")])
    assert txt is None and sent == []


# ── 4. coverage jeblok walau ada BUY (regresi data) → tetap ALERT ───────────
def test_alert_when_coverage_low_despite_d_buy(tmp_path):
    toks = [f"0x{i}" for i in range(10)]
    created = {t: None for t in toks}                # 0% coverage
    txt, sent = _tick(tmp_path, tokens=toks, created=created,
                      rows=[(NOW - 2 * DAY, "D_MIGRATED", "BUY")])
    assert txt is not None and len(sent) == 1
    assert "coverage pool_created_ts: 0/10" in txt
    assert "BUY D_MIGRATED 7 hari: 1" in txt


# ── 5. warmup: proses baru restart tidak langsung alarm ─────────────────────
def test_warmup_blocks_evaluation(tmp_path):
    toks = ["0xa"]
    txt, sent = _tick(tmp_path, tokens=toks,
                      created={t: NOW - 100 * DAY for t in toks},
                      rows=[], uptime=60.0)
    assert txt is None and sent == []


# ── 6. ambang minimum cycle ─────────────────────────────────────────────────
def test_min_cycle_blocks_evaluation(tmp_path):
    toks = ["0xa"]
    txt, sent = _tick(tmp_path, tokens=toks,
                      created={t: NOW - 100 * DAY for t in toks},
                      rows=[], cycle=1)
    assert txt is None and sent == []


# ── 7. file state di luar universe TIDAK dihitung (anti alarm palsu) ────────
def test_states_outside_universe_not_counted(tmp_path):
    toks = ["0xa"]
    created = {"0xa": NOW - 100 * DAY,
               "0xzombie1": None, "0xzombie2": None}   # 257 warisan produksi
    txt, sent = _tick(tmp_path, tokens=toks, created=created,
                      rows=[(NOW - DAY, "D_MIGRATED", "BUY")])
    assert txt is None and sent == []                  # sehat: cov 1/1, bukan 1/3
    assert json.loads((tmp_path / "k94.json").read_text())["tot"] == 1


# ── 8. sehat → marker di-reset supaya episode berikutnya alert segera ───────
def test_healthy_resets_alert_marker(tmp_path):
    toks = ["0xa"]
    created = {t: NOW - 100 * DAY for t in toks}
    mk = _marker(tmp_path, last_check=NOW - 1000, last_alert=NOW - 3600)
    txt, _ = _tick(tmp_path, tokens=toks, created=created,
                   rows=[(NOW - DAY, "D_MIGRATED", "BUY")], marker=mk)
    assert txt is None
    assert json.loads(mk.read_text())["last_alert"] == 0.0


# ── 9. journal hilang → tidak crash, sisa sinyal tetap jalan ────────────────
def test_journal_missing_is_fail_safe(tmp_path):
    toks = ["0xa"]
    sent = []
    txt = engine._k94_tick(
        CYCLES, NOW - READY_UP, tokens=toks,
        state_dir=_state_dir(tmp_path, {t: NOW - 100 * DAY for t in toks}),
        journal=tmp_path / "tidak-ada.csv",
        marker=_marker(tmp_path), tg=sent.append)
    assert txt is not None and len(sent) == 1          # cand>0 & d_buy=0
    assert "terakhir >7 hari / tak ada" in txt


# ── 10. marker rusak → tetap alert (fail-open) ──────────────────────────────
def test_garbage_marker_recovered(tmp_path):
    toks = ["0xa"]
    mk = tmp_path / "k94.json"
    mk.write_text("{bukan json", encoding="utf-8")
    txt, sent = _tick(tmp_path, tokens=toks,
                      created={t: NOW - 100 * DAY for t in toks},
                      rows=[], marker=mk)
    assert txt is not None and len(sent) == 1
    assert json.loads(mk.read_text())["last_alert"] > 0     # marker ditulis sehat


# ── 11. universe kosong → tidak ada evaluasi ────────────────────────────────
def test_empty_universe_returns_none(tmp_path):
    txt, sent = _tick(tmp_path, tokens=[], created={}, rows=[])
    assert txt is None and sent == []


# ── 12. token muda (<72j) bukan kandidat → D nol tapi tidak alert ───────────
def test_young_tokens_are_not_candidates(tmp_path):
    toks = ["0xa", "0xb"]
    created = {t: NOW - 1 * DAY for t in toks}          # umur 1 hari
    txt, sent = _tick(tmp_path, tokens=toks, created=created, rows=[])
    assert txt is None and sent == []


# ═══════════ K94b — DIAGNOSIS: alert wajib sebut PENYEBAB skip ══════════════
# Keluhan nyata (05/10): alert "LANE D STARVASI" menuduh Gecko 429/DexScreener
# padahal coverage sudah 83% — akar sebenarnya gate entry (K24 ghost / K9 basi /
# K91 quality). Tes di bawah mengunci perilaku baru: bucket skip + hint dinamis.

def _journal_msg(tmp: Path, rows) -> Path:
    """rows = [(ts, regime, event_kind, msg)] — msg tanpa koma. Ditulis dgn BOM."""
    p = tmp / "regime_journal.csv"
    body = "".join(f"{ts},0xaa,AAA,{reg},{kind},0.0,0.0,,{msg}\r\n"
                   for ts, reg, kind, msg in rows)
    p.write_text(JHEAD + body, encoding="utf-8-sig")
    return p


def _tick_msg(tmp, *, tokens, created, rows, marker=None, cycle=CYCLES,
              uptime=READY_UP):
    """Varian _tick yg menulis msg di journal (utk uji diagnosis)."""
    sent = []
    txt = engine._k94_tick(
        cycle, NOW - uptime,
        tokens=tokens,
        state_dir=_state_dir(tmp, created),
        journal=_journal_msg(tmp, rows),
        marker=marker if marker is not None else _marker(tmp),
        tg=sent.append)
    return txt, sent


def test_k94b_alert_names_skip_reasons_not_stale_gecko_hint(tmp_path):
    msgs = ["Rabbit SKIP entry: ghost token (bukan base/quote pool, hapus?)"] * 3
    msgs += ["X SKIP entry: D quality (K91) — vol_ratio 0.44 < 1.0"] * 2
    msgs += ["Y SKIP entry: bar 4h stale 400j > 6j (data kline tidak ada)"]
    rows = [(NOW - 3600, "D_MIGRATED", "NOTE", m) for m in msgs]
    txt, sent = _tick_msg(tmp_path, tokens=["0xaa"],
                          created={"0xaa": NOW - 100 * DAY}, rows=rows)
    assert txt is not None and len(sent) == 1
    assert "kandidat bars 4h segar (<6j): 0/1" in txt
    assert "K24 ghost token (bukan base/quote pool) 3" in txt
    assert "K91 D quality (vol_ratio/jam malam) 2" in txt
    assert "K9 bars 4h basi 1" in txt
    assert "Gecko pool 429" not in txt          # hint usang TIDAK dipakai lagi
    assert "prune/repair identitas token" in txt  # hint = blocker dominan (K24)


def test_k94b_fresh_bars_counted_separately(tmp_path):
    d = tmp_path / "regime_state"
    d.mkdir(parents=True, exist_ok=True)
    (d / "0xaa.json").write_text(json.dumps({
        "token": "0xaa", "pool_created_ts": NOW - 100 * DAY,
        "migrated": True, "bars_4h": [[NOW - 3600, 1, 1, 1, 1, 1]]}),
        encoding="utf-8")
    sent = []
    txt = engine._k94_tick(CYCLES, NOW - READY_UP, tokens=["0xaa"], state_dir=d,
                           journal=_journal_msg(tmp_path, []),
                           marker=_marker(tmp_path), tg=sent.append)
    assert txt is not None
    assert "kandidat bars 4h segar (<6j): 1/1" in txt


def test_k94b_coverage_low_keeps_gecko_hint(tmp_path):
    txt, _ = _tick_msg(tmp_path, tokens=["0xaa"], created={"0xaa": None},
                       rows=[(NOW - 3600, "D_MIGRATED", "NOTE", "A SKIP entry: X")])
    assert txt is not None
    assert "Gecko pool 429" in txt              # pemicu = coverage, bukan gate


def test_k94b_k91_dominant_flagged_by_design(tmp_path):
    rows = [(NOW - 3600, "D_MIGRATED", "NOTE",
             "X SKIP entry: D quality (K91) — vol_ratio 0.33 < 1.0")] * 5
    txt, _ = _tick_msg(tmp_path, tokens=["0xaa"],
                       created={"0xaa": NOW - 100 * DAY}, rows=rows)
    assert "BY-DESIGN" in txt and "vol_ratio" in txt


def test_k94b_no_skip_no_fresh_points_to_kline(tmp_path):
    txt, _ = _tick_msg(tmp_path, tokens=["0xaa"],
                       created={"0xaa": NOW - 100 * DAY}, rows=[])
    assert txt is not None
    assert "cek kline fetcher" in txt


def test_k94b_skips_outside_window_or_other_regime_ignored(tmp_path):
    rows = [(NOW - 9 * DAY, "D_MIGRATED", "NOTE", "X SKIP entry: ghost token"),
            (NOW - 3600, "C_POSTPUMP", "NOTE", "Y SKIP entry: ghost token"),
            (NOW - 3600, "C_POSTPUMP", "BUY", "Z masuk")]     # BUY lane lain ≠ lane D
    txt, _ = _tick_msg(tmp_path, tokens=["0xaa"],
                       created={"0xaa": NOW - 100 * DAY}, rows=rows)
    assert "tak ada SKIP tercatat" in txt


def test_k94b_skip_buckets_fail_safe_on_junk(tmp_path):
    """Journal rusak/kolom aneh → hitung 0, tidak meledak."""
    p = tmp_path / "regime_journal.csv"
    p.write_text("ts,token,symbol,regime,event_kind,price,usd,outcome_pct,msg\r\n"
                 "bukan-angka,0xaa,AAA,D_MIGRATED,NOTE,0,0,,\r\n", encoding="utf-8")
    n, sk = engine._k94_skips(p, NOW)
    assert n == 0 and sk == []
    assert engine._k94_skips(tmp_path / "tidak-ada.csv", NOW) == (0, [])


def test_k94b_bom_journal_still_counts(tmp_path):
    """Regresi 05/10: journal produksi diawali BOM → kolom jadi '\\ufeffts'.

    Dgn encoding utf-8 biasa ts jatuh ke 0 → semua baris terbuang → n=0
    (alert selalu bilang 'tak ada SKIP'). Wajib utf-8-sig.
    """
    p = tmp_path / "regime_journal.csv"
    body = (JHEAD + f"{NOW - 3600},0xaa,AAA,D_MIGRATED,NOTE,0.0,0.0,,"
            "X SKIP entry: ghost token (bukan base/quote pool, hapus?)\r\n")
    p.write_text(body, encoding="utf-8-sig")               # ← BOM
    n, sk = engine._k94_skips(p, NOW)
    assert n == 1, f"BOM bikin ts tak kebaca (n={n})"
    assert sk and sk[0][0].startswith("K24 ghost")
    assert sk[0][1] == 1


# ═══════════════ K94c (10/10) — bug kembar: d_buy buta BOM ══════════════════
# Ditemukan saat audit 10/10: _k94_skips sudah di-fix 05/10 (utf-8-sig) tapi
# _k94_stats MASIH utf-8 → row.get("ts")=None → d_buy SELALU 0 di produksi
# (terbukti: journal nyata d_buy=0 vs 49 dgn sig). Konsekuensi: syarat starvasi
# (d_buy==0 & cand>0) selalu True → alarm "LANE D STARVASI" positif palsu
# permanen. Tes ini menembak LEWAT _k94_tick (bukan _k94_skips) dgn journal
# ber-BOM, jadi jalur itu tak bisa lagi lolos tanpa fix.

def test_k94c_d_buy_counted_through_tick_on_bom_journal(tmp_path):
    mk = _marker(tmp_path)
    txt, sent = _tick(tmp_path, tokens=["0xaa"],
                      created={"0xaa": NOW - 100 * DAY},
                      rows=[(NOW - 2 * DAY, "D_MIGRATED", "BUY")], marker=mk)
    assert txt is None and sent == [], "sehat (ada BUY D 2h lalu) → wajib senyap"
    d = json.loads(mk.read_text())
    assert d["d_buy"] == 1, f"d_buy buta BOM (d={d})"
    assert d["last_alert"] == 0.0


def test_k94c_bom_d_buy_outside_window_is_zero(tmp_path):
    """Kontrol: BUY D di luar jendela tetap dihitung 0 → alert sah."""
    mk = _marker(tmp_path)
    txt, _ = _tick(tmp_path, tokens=["0xaa"],
                   created={"0xaa": NOW - 100 * DAY},
                   rows=[(NOW - 20 * DAY, "D_MIGRATED", "BUY")], marker=mk)
    assert txt is not None and "LANE D STARVASI" in txt
    assert json.loads(mk.read_text())["d_buy"] == 0
