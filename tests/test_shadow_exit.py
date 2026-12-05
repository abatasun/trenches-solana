# -*- coding: utf-8 -*-
"""SHADOW-EXIT test (13/10) — bayangan aturan exit wajib LOG-ONLY.

Kontrak yang diuji:
  * flag mati -> nol baris, nol file (rollback 1 flag benar-benar nol efek);
  * 3 aturan kandidat terpicu tepat pada ambangnya (LQ<=0,60 / TR8-10-12 / NOMFE);
  * dedupe: satu baris per (token, aturan, entry) -> file tak membengkak;
  * guard data junk (px 0/None/NaN) -> tak menulis, tak raise;
  * statis: engine memanggil shadow di 2 jalur (K85 + main loop).
"""
import json
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from regime import shadow_exit as S


def _cfg(**kw):
    base = dict(shadow_exit_enabled=True, shadow_exit_lq_thr=0.60,
                shadow_exit_trails=(8.0, 10.0, 12.0), shadow_exit_nomfe_pct=10.0)
    base.update(kw)
    return SimpleNamespace(**base)


def _st(liq=None):
    return SimpleNamespace(liq_history=list(liq or []))


def _rows(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def test_mati_tak_menulis(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "PATH", tmp_path / "x.jsonl")
    S.reset()
    out = S.observe(_cfg(shadow_exit_enabled=False), _st([100, 90, 80, 70]),
                    "0xabc", "TKN", live_px=0.9, entry_px=1.0,
                    peak_px=1.5, trail_pct=0.2, bars=5)
    assert out == []
    assert _rows(str(S.PATH)) == []


def test_lq_terpicu_di_ambang(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "PATH", tmp_path / "x.jsonl")
    S.reset()
    out = S.observe(_cfg(), _st([40000, 30000, 25000, 20000]), "0xabc", "TKN",
                    live_px=0.95, entry_px=1.0, peak_px=1.0, trail_pct=0.2, bars=1)
    assert [r["rule"] for r in out] == ["LQ"]
    r = out[0]
    assert r["liq_ratio"] == 0.5 and r["would_pct"] == -5.0
    assert len(_rows(str(S.PATH))) == 1


def test_lq_tidak_terpicu(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "PATH", tmp_path / "x.jsonl")
    S.reset()
    out = S.observe(_cfg(), _st([40000, 38000, 37000, 36000]), "0xabc", "TKN",
                    live_px=1.0, entry_px=1.0, peak_px=1.0, trail_pct=0.5, bars=0)
    assert out == []


def test_trail_hanya_yang_terlewati(tmp_path, monkeypatch):
    """peak 100, live 91 -> cuma TR8 (8%: 92; 10%: 90 tidak)."""
    monkeypatch.setattr(S, "PATH", tmp_path / "x.jsonl")
    S.reset()
    out = S.observe(_cfg(), _st([]), "0xabc", "TKN", live_px=91.0, entry_px=100.0,
                    peak_px=100.0, trail_pct=0.2, bars=1)
    assert [r["rule"] for r in out] == ["TR8"]


def test_trail_dedupe_dan_reset_per_entry(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "PATH", tmp_path / "x.jsonl")
    S.reset()
    a = S.observe(_cfg(), _st([]), "0xabc", "TKN", live_px=90.0, entry_px=100.0,
                  peak_px=100.0, trail_pct=0.2, bars=1)
    b = S.observe(_cfg(), _st([]), "0xabc", "TKN", live_px=90.0, entry_px=100.0,
                  peak_px=100.0, trail_pct=0.2, bars=1)
    assert len(a) >= 1 and b == []                      # dedupe
    c = S.observe(_cfg(), _st([]), "0xabc", "TKN", live_px=50.0, entry_px=55.0,
                  peak_px=55.0, trail_pct=0.2, bars=1)  # entry beda -> posisi baru
    assert len(c) >= 1


def test_nomfe_posisi_mati(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "PATH", tmp_path / "x.jsonl")
    S.reset()
    out = S.observe(_cfg(), _st([]), "0xabc", "TKN", live_px=101.0, entry_px=100.0,
                    peak_px=102.0, trail_pct=0.2, bars=3)
    assert [r["rule"] for r in out] == ["NOMFE"]
    assert out[0]["mfe_pct"] == 2.0


def test_guard_px_junk(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "PATH", tmp_path / "x.jsonl")
    S.reset()
    for lp in (None, 0, 0.0, float("nan")):
        assert S.observe(_cfg(), _st([10, 9, 8, 7]), "0xabc", "TKN", live_px=lp,
                         entry_px=1.0, peak_px=1.0, trail_pct=0.2, bars=9) == []
    assert _rows(str(S.PATH)) == []


def test_lane_ditandai(tmp_path, monkeypatch):
    """Baris lane shadow tak boleh tercampur lane live (studi exit bersih)."""
    monkeypatch.setattr(S, "PATH", tmp_path / "x.jsonl")
    S.reset()
    a = S.observe(_cfg(), _st([]), "0xaaa", "TKN", live_px=90.0, entry_px=100.0,
                  peak_px=100.0, trail_pct=0.2, bars=1, lane="shadow")
    assert a and all(r["lane"] == "shadow" for r in a)
    b = S.observe(_cfg(), _st([]), "0xbbb", "TKN2", live_px=90.0, entry_px=100.0,
                  peak_px=100.0, trail_pct=0.2, bars=1)
    assert b and b[0]["lane"] == "live"


def test_path_bukan_jurnal_dan_engine_wired():
    assert S.PATH.name == "regime_shadow_exit.jsonl"
    assert "journal" not in S.PATH.name.lower()          # tak boleh sentuh jurnal
    src = open(os.path.join(os.path.dirname(__file__), "..", "src", "regime",
                            "engine.py"), encoding="utf-8").read()
    assert src.count("_shadow_observe") >= 2             # K85 + main loop
    assert "shadow_exit" in src


# --- [K156 07/11] guard umur TR scoped per-trail: TR10 saja (default cfg) ---
# Bukti replay (tools/_replay_k156_guard.py): guard TR*-luas membuang +$333
# nilai positif (TR8 bars=0 +$321 & TR12 bars=0 +$36 ikut tersapu) → DITOLAK;
# final: bars < shadow_exit_tr_min_bars diterapkan HANYA utk trail dlm
# shadow_exit_tr_min_bars_trails (default (10.0,)).

def test_k156_tr10_guard_blok_bars0_tr8_lewat(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "PATH", tmp_path / "x.jsonl")
    S.reset()
    cfg = _cfg(shadow_exit_tr_min_bars=1, shadow_exit_tr_min_bars_trails=(10.0,))
    # live 90 @ peak 100: TR8 (≤92) & TR10 (≤90) terpicu; bars=0 → TR10 doang diblok
    out0 = S.observe(cfg, _st([]), "0xabc", "TKN", live_px=90.0, entry_px=100.0,
                     peak_px=100.0, trail_pct=0.2, bars=0)
    assert [r["rule"] for r in out0] == ["TR8"]
    S.reset()
    # TR8 bars=0 TIDAK tersentuh guard (replay: +$321 positif)
    out8 = S.observe(cfg, _st([]), "0xabc", "TKN", live_px=91.5, entry_px=100.0,
                     peak_px=100.0, trail_pct=0.2, bars=0)
    assert [r["rule"] for r in out8] == ["TR8"]
    S.reset()
    out1 = S.observe(cfg, _st([]), "0xabc", "TKN", live_px=90.0, entry_px=100.0,
                     peak_px=100.0, trail_pct=0.2, bars=1)
    assert [r["rule"] for r in out1] == ["TR8", "TR10"]  # bars=1 → TR10 lolos lagi


def test_k156_guard_mati_dan_bars_none(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "PATH", tmp_path / "x.jsonl")
    S.reset()
    out = S.observe(_cfg(shadow_exit_tr_min_bars=0), _st([]), "0xabc", "TKN",
                    live_px=90.0, entry_px=100.0, peak_px=100.0, trail_pct=0.2,
                    bars=0)
    assert [r["rule"] for r in out] == ["TR8", "TR10"]   # 0 = perilaku lama
    S.reset()
    outn = S.observe(_cfg(shadow_exit_tr_min_bars=1, shadow_exit_tr_min_bars_trails=(10.0,)),
                     _st([]), "0xabc", "TKN", live_px=90.0, entry_px=100.0,
                     peak_px=100.0, trail_pct=0.2, bars=None)
    assert [r["rule"] for r in outn] == ["TR8", "TR10"]  # bars None → fail-open
    # cfg lama tanpa atribut → guard mati (kompatibilitas namespace parsial)
    S.reset()
    outo = S.observe(_cfg(), _st([]), "0xabc", "TKN", live_px=90.0, entry_px=100.0,
                     peak_px=100.0, trail_pct=0.2, bars=0)
    assert [r["rule"] for r in outo] == ["TR8", "TR10"]


def test_k156_scope_hanya_tr10_tr8_tr12_lewat(tmp_path, monkeypatch):
    """live 88: TR8+TR10+TR12 semua terpicu; bars=0 → hanya TR10 diblok."""
    monkeypatch.setattr(S, "PATH", tmp_path / "x.jsonl")
    S.reset()
    cfg = _cfg(shadow_exit_tr_min_bars=1, shadow_exit_tr_min_bars_trails=(10.0,))
    out = S.observe(cfg, _st([]), "0xabc", "TKN", live_px=88.0, entry_px=100.0,
                    peak_px=100.0, trail_pct=0.2, bars=0)
    assert [r["rule"] for r in out] == ["TR8", "TR12"]


def test_k156_guard_tak_sentuh_lq_nomfe_tp(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "PATH", tmp_path / "x.jsonl")
    S.reset()
    cfg = _cfg(shadow_exit_tr_min_bars=1)
    outlq = S.observe(cfg, _st([40000, 30000, 25000, 20000]), "0xabc", "TKN",
                      live_px=0.95, entry_px=1.0, peak_px=1.0, trail_pct=0.2,
                      bars=0)
    assert [r["rule"] for r in outlq] == ["LQ"]          # LQ tetap tercatat
    S.reset()
    outnf = S.observe(cfg, _st([]), "0xabc", "TKN", live_px=101.0, entry_px=100.0,
                      peak_px=102.0, trail_pct=0.2, bars=3)
    assert [r["rule"] for r in outnf] == ["NOMFE"]       # NOMFE tetap tercatat
    S.reset()
    outtp = S.observe(_cfg(shadow_exit_tr_min_bars=1, sizing_tiers=((10_000.0, 50.0, 40.0),),
                           shadow_tp_tiers=(5.0,)), _st([]), "0xabc", "TKN",
                      live_px=105.0, entry_px=100.0, peak_px=105.0, trail_pct=0.2,
                      bars=0, mcap_entry=50_000.0)
    assert [r["rule"] for r in outtp] == ["TP5"]         # TP tier tetap tercatat
