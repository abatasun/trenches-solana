# -*- coding: utf-8 -*-
"""Tes K101: depth_status EMPTY bukan err + prioritas BUY/SELL di flush."""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "tests"))

from test_shadow_onchain import FakeView, make, rows, tok  # noqa: E402

from regime import shadow_onchain as so  # noqa: E402


def test_k101_empty_pool_tak_menyalakan_depth_err(tmp_path):
    """depth_reader kembalikan depth_status=EMPTY (pool sepi) -> tanpa depth_err."""
    s = make(tmp_path, depth_reader=lambda it, view, r: {"depth_status": "EMPTY", "n_logs": 0})
    rec = s.sample_now(tok(1), cycle=1)
    assert rec["px_onchain"] is not None                 # C3 tetap utuh
    assert "depth_err" not in rec, rec.get("depth_err")
    assert rec["depth_status"] == "EMPTY"
    assert rows(s.path)[0]["depth_status"] == "EMPTY"


def test_k101_rpc_gagal_tetap_depth_err(tmp_path):
    """NoHopAvailable dsb tetap depth_err — sinyal RPC rusak tak hilang."""
    def boom(it, view, r):
        raise RuntimeError("NoHopAvailable: eth_getLogs gagal (5 hop)")
    s = make(tmp_path, depth_reader=boom)
    rec = s.sample_now(tok(2), cycle=1)
    assert rec["depth_err"].startswith("RuntimeError")
    assert "depth_status" not in rec


def test_k101_depth_ok_punya_status(tmp_path):
    """Depth terukur -> depth_status=OK + depth_m2_usd (skema tak rusak)."""
    s = make(tmp_path, depth_reader=lambda it, view, r: {"depth_status": "OK",
                                                         "depth_m2_usd": "555.5"})
    rec = s.sample_now(tok(3), cycle=1)
    assert rec["depth_status"] == "OK" and rec["depth_m2_usd"] == "555.5"
    assert "depth_err" not in rec


def test_k101_flush_prioritas_token_event(tmp_path):
    """Budget tipis: item BUY/SELL didahulukan, non-event boleh ter-skip."""
    calls = []

    def slow_reader(item, view):
        calls.append(item["token"][:16])
        from test_shadow_onchain import reader
        return reader()(item, view)

    s = make(tmp_path, reader=slow_reader)
    s.budget_s = 0.05                                    # cuma cukup ~1 item
    s._spent[9] = 0.0
    # non-event duluan di _pending (urutan insert), BUY menyusul
    s.add(tok(4), cycle=9)
    s.add(tok(5), symbol="BUYER", pool="0x" + "22" * 32, px_api=0.001,
          px_src="live_px", ev_kind="BUY", cycle=9)
    out = s.flush(cycle=9)
    assert out["n"] >= 1
    # item pertama yang dibaca WAJIB token ber-event
    assert calls[0] == tok(5)[:16], calls
    first_rec = rows(s.path)[0]
    assert first_rec["token16"] == tok(5)[:16]


def test_k101_flush_semua_non_event_tetap_terbaca(tmp_path):
    """Tanpa token ber-event, urutan lama dipertahankan (stabil)."""
    calls = []

    def cap_reader(item, view):
        calls.append(item["token"][:16])
        from test_shadow_onchain import reader
        return reader()(item, view)

    s = make(tmp_path, reader=cap_reader)
    s.add(tok(6), cycle=2)
    s.add(tok(7), cycle=2)
    s.flush(cycle=2)
    assert calls == [tok(6)[:16], tok(7)[:16]]
