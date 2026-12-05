# -*- coding: utf-8 -*-
"""K149 — test shadow_blocked_report (outcome join utk gate-entry shadow, log-only).

Kontrak yang diuji (fixture deterministik, NOL network/RPC):
1. load_blocked_rows: gabung 3 sumber, baris px<=0/NaN/hilang ditolak (fail-open).
2. resolve_token: alamat 42 char lolos; prefix <10 char → None (jangan menebak);
   prefix ambigu (2 kandidat) → None; prefix unik → alamat penuh.
3. outcome_from_entry: bar ts < blok+H TIDAK dipakai (anti look-ahead); bar pertama
   ts >= blok+H dipakai; outcome = close/entry-1; entry<=0/tanpa bar → None.
4. agg_group & verdict: campuran measured/NO-DATA; avg<0 → gate benar; avg>0 → gate salah.
5. report(): teks utuh berisi header, gate, split TRAIN/OOS, label lot hipotetis.
6. fail-open: jsonl rusak/baris aneh tidak melempar exception.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(r"D:/bots/trenches-playbook-bot")
TOOLS = str(ROOT / "tools")

# Mock di level import SEBELUM modul tool dimuat: arahkan semua path ke tmp_path
# (tool membaca LOGS di level modul via Path konstan → kita monkeypatch attribute-nya
# setelah import; karena LOGS/STATE_DIR/JOURNAL dipakai runtime, patch post-import cukup).


@pytest.fixture()
def mod(tmp_path, monkeypatch):
    if TOOLS not in sys.path:
        sys.path.insert(0, TOOLS)
    import shadow_blocked_report as m
    monkeypatch.setattr(m, "LOGS", tmp_path)
    monkeypatch.setattr(m, "STATE_DIR", tmp_path / "regime_state")
    monkeypatch.setattr(m, "JOURNAL", tmp_path / "regime_journal.csv")
    monkeypatch.setattr(m, "SOURCES", [
        ("cdist", tmp_path / "regime_shadow_cdist_blocked.jsonl", "px"),
        ("mkt", tmp_path / "regime_shadow_mkt_blocked.jsonl", "entry_px"),
        ("bvr", tmp_path / "regime_shadow_bvr_blocked.jsonl", "entry_px"),
    ])
    m.reset_resolve_cache()  # reset cache prefix (fixture ganti STATE_DIR)
    return m


ADDR_FULL = "0x" + "ab" * 20  # 42 char
ADDR_OTHER = "0x" + "cd" * 20


def _write(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def _state(tmp_path, addr, bars):
    _write(tmp_path / "regime_state" / f"{addr}.json", [])  # placeholder, isi manual
    p = tmp_path / "regime_state" / f"{addr}.json"
    p.write_text(json.dumps({"token": addr, "bars_4h": bars}), encoding="utf-8")


# ---------------------------------------------------------------- 1
def test_load_blocked_rows_merges_and_filters(mod, tmp_path):
    _write(tmp_path / "regime_shadow_cdist_blocked.jsonl",
           [{"ts": 100.0, "token16": ADDR_FULL, "symbol": "A", "px": 1.5},
            {"ts": 101.0, "token16": ADDR_FULL, "symbol": "A", "px": 0.0},   # px<=0 → tolak
            {"ts": None, "token16": ADDR_FULL, "symbol": "A", "px": 1.0},    # ts None → tolak
            {"ts": 102.0, "token16": ADDR_FULL, "symbol": "A"},])            # px hilang → tolak
    _write(tmp_path / "regime_shadow_bvr_blocked.jsonl",
           [{"ts": 50.0, "token16": "0xabc1234567", "symbol": "B", "entry_px": 2.0}])
    (tmp_path / "regime_shadow_mkt_blocked.jsonl").write_text("{rusak\n", encoding="utf-8")  # fail-open
    rows = mod.load_blocked_rows()
    assert len(rows) == 2
    assert [r["gate"] for r in rows] == ["bvr", "cdist"]  # sort by ts
    assert rows[1]["entry_px"] == 1.5


# ---------------------------------------------------------------- 2
def test_resolve_token_full_and_prefix(mod, tmp_path):
    # alamat penuh dipakai langsung tanpa index
    assert mod.resolve_token(ADDR_FULL) == ADDR_FULL
    # prefix pendek → None
    assert mod.resolve_token("0x1234") is None
    # prefix ambigu: dua alamat beda dgn prefix sama → None
    _state(tmp_path, ADDR_FULL, [])
    _state(tmp_path, ADDR_FULL[:-1] + "e", [])
    mod.reset_resolve_cache()
    assert mod.resolve_token(ADDR_FULL[:20]) is None
    # prefix unik → alamat penuh
    _state(tmp_path, ADDR_OTHER, [])
    mod.reset_resolve_cache()
    assert mod.resolve_token(ADDR_OTHER[:20]) == ADDR_OTHER


# ---------------------------------------------------------------- 3
def test_outcome_from_entry_no_lookahead(mod):
    # bar 4h: blok di ts=0, entry 1.0; bar ts 1..3 BELUM boleh (close mid), bar ts=4 boleh
    bars = [(0.0, 1.20), (1.0, 2.00), (2.0, 0.50), (4.0, 1.10), (8.0, 0.90)]
    assert mod.outcome_from_entry(bars, 1.0, 0.0, 4.0) == pytest.approx(10.0)   # bar ts=4 → +10%
    assert mod.outcome_from_entry(bars, 1.0, 0.0, 7.9) == pytest.approx(-10.0)  # bar ts=8 → -10%
    assert mod.outcome_from_entry(bars, 1.0, 0.0, 100.0) is None                 # tak ada bar future
    assert mod.outcome_from_entry(bars, 0.0, 0.0, 4.0) is None                   # entry px<=0
    assert mod.outcome_from_entry([], 1.0, 0.0, 4.0) is None


# ---------------------------------------------------------------- 4
def test_token_level_and_fragility(mod):
    outcomes = [
        {"addr": "0xaaa", "symbol": "FOBO", "outcome": 648.0, "mcap_usd": 3_000_000.0},
        {"addr": "0xaaa", "symbol": "FOBO", "outcome": 648.0, "mcap_usd": 2_600_000.0},  # duplikat baris
        {"addr": "0xbbb", "symbol": "LOBIN", "outcome": 1.6, "mcap_usd": 1_400_000.0},
        {"addr": "0xccc", "symbol": "PIZZA", "outcome": -50.0, "mcap_usd": 500_000.0},
        {"addr": "0xddd", "symbol": "BTC", "outcome": -100.0, "mcap_usd": None},
    ]
    ts = mod.token_level(outcomes)
    assert len(ts) == 4  # 0xaaa digabung jadi 1 suara
    assert ts["0xaaa"]["avg"] == pytest.approx(648.0)
    assert ts["0xaaa"]["mcap_max"] == 3_000_000.0
    frag = mod.fragility(ts)  # net +499,6 - 648 = -148,4 → negatif
    assert frag is not None and frag < 0
    assert mod.fragility({"0xa": {"avg": 1.0}, "0xb": {"avg": 2.0}}) is None  # <3 token


def test_agg_group_and_verdict(mod, tmp_path):
    # format bar asli 6-elemen: [ts, o, h, l, c, vol]
    bars = [[0.0, 1, 1, 1, 1.0, 10.0], [100.0, 1, 1.5, 1, 1.5, 10.0]]
    _state(tmp_path, ADDR_FULL, bars)
    rows = [
        {"gate": "cdist", "ts": 0.0, "token16": ADDR_FULL, "symbol": "A", "entry_px": 1.0},   # → +50%
        {"gate": "cdist", "ts": 0.0, "token16": "0xdeadbeef00", "symbol": "B", "entry_px": 1.0},  # no state → NO-DATA
    ]
    cache = {"addr": {}}
    a = mod.agg_group(rows, cache, 100.0)
    assert a["n"] == 2 and a["measured"] == 1 and a["nodata"] == 1
    assert a["avg"] == pytest.approx(50.0) and a["pos"] == 1
    assert mod.verdict(a).startswith("GATE SALAH")
    a2 = mod.agg_group([dict(rows[0], entry_px=2.0)], {"addr": {}}, 100.0)  # 1.5/2-1 = -25%
    assert a2["avg"] == pytest.approx(-25.0)
    assert mod.verdict(a2).startswith("GATE BENAR")
    assert mod.verdict({"avg": None}) == "NO-DATA"


# ---------------------------------------------------------------- 5
def test_report_full_text(mod, tmp_path):
    # format bar asli 6-elemen: [ts, o, h, l, c, vol] — 3 token biar cabang fragility aktif
    bars_up = [[0.0, 1, 1, 1, 1.0, 10.0], [4 * 3600.0, 1, 1, 0.8, 0.8, 10.0], [72 * 3600.0, 1, 1.2, 1, 1.2, 10.0]]
    bars_dn = [[0.0, 1, 1, 1, 1.0, 10.0], [72 * 3600.0, 1, 1, 0.7, 0.7, 10.0]]
    _state(tmp_path, ADDR_FULL, bars_up)   # A: naik
    _state(tmp_path, ADDR_OTHER, bars_dn)  # C: turun
    _state(tmp_path, "0x" + "ee" * 20, bars_dn)  # D: turun
    _write(tmp_path / "regime_shadow_cdist_blocked.jsonl",
           [{"ts": 0.0, "token16": ADDR_FULL, "symbol": "A", "px": 1.0},
            {"ts": 5 * 3600.0, "token16": ADDR_FULL, "symbol": "A", "px": 0.9},
            {"ts": 0.0, "token16": ADDR_OTHER, "symbol": "C", "px": 1.0},
            {"ts": 0.0, "token16": "0x" + "ee" * 20, "symbol": "D", "px": 1.0}])
    txt = mod.report(horizons_h=(24.0,), lot_usd=100.0)
    assert "SHADOW-BLOCKED REPORT" in txt
    assert "CDIST" in txt  # nama gate tampil
    assert "TRAIN" in txt and "OOS" in txt
    assert "lot hipotetis $100" in txt  # label eksplisit, bukan P&L nyata
    assert "survivorship" in txt
    assert "TOKEN-UNIK" in txt          # basis token unik dicetak otomatis
    assert "buang teratas" in txt       # tes rapuh ikut tercetak


# ---------------------------------------------------------------- 6
def test_liq_layer_filters_zombies_and_flips_verdict(mod, tmp_path):
    # [K158b 10/11] lapis LIQ>=50k: token zombie-liq (liq $600) naik tinggi →
    # vonis mentah "GATE SALAH", tapi setelah zombie dibuang vonis "BENAR".
    bars_up = [[0.0, 1, 1, 1, 1.0, 10.0], [72 * 3600.0, 1, 2, 1, 2.0, 10.0]]   # +100%
    bars_dn = [[0.0, 1, 1, 1, 1.0, 10.0], [72 * 3600.0, 1, 1, 0.6, 0.6, 10.0]]  # -40%
    _state(tmp_path, ADDR_FULL, bars_up)    # zombie naik
    _state(tmp_path, ADDR_OTHER, bars_dn)   # likuid turun
    _state(tmp_path, "0x" + "11" * 20, bars_dn)
    _write(tmp_path / "regime_shadow_bvr_blocked.jsonl",
           [{"ts": 0.0, "token16": ADDR_FULL, "symbol": "Z", "entry_px": 1.0, "liq_usd": 600.0},
            {"ts": 0.0, "token16": ADDR_OTHER, "symbol": "L1", "entry_px": 1.0, "liq_usd": 250000.0},
            {"ts": 0.0, "token16": "0x" + "11" * 20, "symbol": "L2", "entry_px": 1.0, "liq_usd": 90000.0}])
    txt = mod.report(horizons_h=(24.0,), lot_usd=100.0)
    assert "LIQ>=50k" in txt                       # lapis likuiditas dicetak
    assert "dibuang zombie: 1" in txt              # zombie terhitung eksplisit
    # baris LIQ: 2 token likuid turun → net negatif
    liq_line = [l for l in txt.splitlines() if "LIQ>=50k" in l][0]
    assert "BENAR" in liq_line


# ---------------------------------------------------------------- 7
def test_px_sanity_blocks_stale(mod):
    # FOBO-case: bar sekitar blok ~0.003, px tercatat 0.000417 (stale 8x) → ditolak
    bars = [(0.0, 0.0033), (4 * 3600.0, 0.0034), (8 * 3600.0, 0.0029), (12 * 3600.0, 0.0031)]
    row = {"ts": 4 * 3600.0, "entry_px": 0.000417}
    assert mod.px_sanity(row, bars) is False
    # px segar dalam range → lolos
    assert mod.px_sanity({"ts": 4 * 3600.0, "entry_px": 0.0030}, bars) is True
    # tanpa bar pembanding → lolos (tak bisa divonis)
    assert mod.px_sanity({"ts": 999 * 3600.0, "entry_px": 0.0001}, bars) is True
    # stale dihitung sbg kategori terpisah di agg_group
    rows = [{"gate": "cdist", "ts": 4 * 3600.0, "token16": ADDR_FULL, "symbol": "A", "entry_px": 0.000417}]
    cache = {"addr": {ADDR_FULL: ADDR_FULL, "id": None}}
    cache["bars"] = {ADDR_FULL: bars} if False else cache.get("bars", {})
    a = mod.agg_group(rows, {"addr": {id(rows[0]): ADDR_FULL}, ADDR_FULL: bars}, 100.0)
    assert a["stale"] == 1 and a["measured"] == 0


def test_report_fail_open_on_empty(mod, tmp_path):
    txt = mod.report()
    assert "SHADOW-BLOCKED REPORT" in txt and "tidak ada" in txt
