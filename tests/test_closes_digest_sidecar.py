# -*- coding: utf-8 -*-
"""Regresi closes_digest: sidecar koreksi OTORITATIF (09/10).

Konteks bug: digest menuliskan `# = angka jujur : $+234,823.21` — sama dgn
`total dilaporkan`, padahal 1 baris phantom ($235.154) mendominasi. Heuristik
K96 tidak menangkapnya (cache GMGN basi). Fix: baca
`logs/regime_journal_corrections.csv` (sumber sama dgn bot TG) → usd_real.

Deterministik, tanpa jaringan: `token_px_ref` di-stub (px_ref None → k96 False).
"""
import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

TOOL = Path(r"D:/bots/trenches-playbook-bot/tools/closes_digest.py")
PY = sys.executable

spec = importlib.util.spec_from_file_location("closes_digest_test", TOOL)
cd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cd)

FIELDS = ["token", "event_kind", "ts", "price", "regime", "symbol",
          "outcome_pct", "usd", "msg", "mcap_usd"]

PH = "0x385f4f8ae47651"      # phantom 236× (K92b2)
RL = "0xbbb0000000000001"    # baris normal (cut-loss)
TS_BUY_PH, TS_SELL_PH = 1_000, 2_000
TS_BUY_RL, TS_SELL_RL = 1_100, 1_500

_journal = [
    {"token": PH, "event_kind": "BUY",  "ts": TS_BUY_PH,  "price": "1e-05",
     "regime": "D_MIGRATED", "symbol": "PHANTOM", "outcome_pct": "", "usd": "",
     "msg": "", "mcap_usd": ""},
    {"token": PH, "event_kind": "SELL", "ts": TS_SELL_PH, "price": "2.36e-03",
     "regime": "D_MIGRATED", "symbol": "PHANTOM", "outcome_pct": "23515.4",
     "usd": "235154.19", "msg": "TP (exit-only)", "mcap_usd": "100000"},
    {"token": RL, "event_kind": "BUY",  "ts": TS_BUY_RL,  "price": "1e-05",
     "regime": "D_MIGRATED", "symbol": "REAL", "outcome_pct": "", "usd": "",
     "msg": "", "mcap_usd": ""},
    {"token": RL, "event_kind": "SELL", "ts": TS_SELL_RL, "price": "8.6e-06",
     "regime": "D_MIGRATED", "symbol": "REAL", "outcome_pct": "-14.0",
     "usd": "-140.0", "msg": "cut-loss dini 12%", "mcap_usd": "50000"},
]

_corr = [{"data_row": 2, "file_line": 3, "ts": TS_SELL_PH, "token": PH,
          "symbol": "PHANTOM", "kind": "SELL", "usd_as_written": "235154.19",
          "usd_real": "0.0", "reason": "K92b2 phantom: live+bar px 236x"}]


def _w(path: Path, rows, fields):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def _build(tmp_path: Path):
    j = tmp_path / "regime_journal.csv"
    c = tmp_path / "regime_journal_corrections.csv"
    _w(j, _journal, FIELDS)
    _w(c, _corr, list(_corr[0].keys()))
    return j, c


def _closes(j: Path, c: Path):
    corr = cd.load_corrections(c)
    return cd.apply_corrections([cd.annotate(x) for x in cd.pair_closes(cd.load(j))], corr), corr


def test_loader_key_and_apply(tmp_path):
    j, c = _build(tmp_path)
    closes, corr = _closes(j, c)
    assert ("0x385f4f8ae47651", str(TS_SELL_PH)) in corr, corr.keys()
    ph = [x for x in closes if x["token16"] == PH][0]
    rl = [x for x in closes if x["token16"] == RL][0]
    assert cd.is_corrected(ph) and ph["usd_real"] == 0.0
    assert ph["usd_as_written"] == 235154.19
    assert ph["pct_real"] == 0.0
    assert cd.eff_usd(ph) == 0.0, "phantom harus jadi $0 (bukan $235.154)"
    assert not cd.is_corrected(rl) and cd.eff_usd(rl) == -140.0


def test_totals_split_aswritten_vs_honest(tmp_path):
    j, c = _build(tmp_path)
    closes, _ = _closes(j, c)
    t = cd.totals(closes)
    assert t["corr_n"] == 1
    assert round(t["gross"], 2) == 235014.19, t["gross"]      # as-written
    assert round(t["corr_written"], 2) == 235154.19
    assert round(t["corr_real"], 2) == 0.0
    assert round(t["excl"], 2) == -140.0, t["excl"]           # angka jujur
    assert t["n_live"] == 1 and t["wins_live"] == 0
    assert t["excl"] != t["gross"], "angka jujur TIDAK boleh = as-written"


def test_render_marks_correction(tmp_path):
    j, c = _build(tmp_path)
    closes, _ = _closes(j, c)
    lines = cd.render(closes)
    ph = [x for x in lines if PH in x][0]
    assert "⚠️KOREKSI" in ph and "as-written" in ph and "+235,154" in ph
    assert ph.startswith("⚪"), ph
    rl = [x for x in lines if RL in x][0]
    assert "KOREKSI" not in rl


def test_missing_sidecar_is_noop(tmp_path):
    j, _ = _build(tmp_path)
    gone = tmp_path / "tidak-ada.csv"
    closes, corr = _closes(j, gone)
    assert corr == {}
    assert not any(cd.is_corrected(x) for x in closes)
    t = cd.totals(closes)
    assert round(t["excl"], 2) == round(t["gross"], 2) == 235014.19


def test_cli_end_to_end(tmp_path):
    j, c = _build(tmp_path)
    r = subprocess.run([PY, str(TOOL), "--source", str(j), "--corrections", str(c),
                        "-n", "5"], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    out = r.stdout
    assert "total dilaporkan (as-written)" in out and "235,014.19" in out, out
    assert "koreksi sidecar (1 baris)" in out and "235,154.19" in out, out
    assert "= angka jujur" in out and "-140.00" in out, out


if __name__ == "__main__":
    import tempfile
    ok = 0
    for fn in (test_loader_key_and_apply, test_totals_split_aswritten_vs_honest,
               test_render_marks_correction, test_missing_sidecar_is_noop,
               test_cli_end_to_end):
        with tempfile.TemporaryDirectory() as d:
            fn(Path(d))
        print(f"  PASS {fn.__name__}")
        ok += 1
    print(f"{ok}/5 PASS (standalone)")
