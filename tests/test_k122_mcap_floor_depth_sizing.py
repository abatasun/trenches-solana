# -*- coding: utf-8 -*-
"""K122 tests — floor mcap global + sizing berbasis kedalaman pool.

- Gate floor: BUY mcap < 500k ditolak (NOTE) di SEMUA regime; mcap None fail-open;
  SELL tak tersentuh; flag off → no-op.
- Depth sizing: usd di-resize ke liq*2*cap/100 (impact est K33 tetap <= cap);
  liq kosong fail-open; A_EARLY tidak diresize (tranching utuh).
Mock import-level mengikuti pola test_k109 (ekstrak fungsi dari source engine).
Fixture deterministik, tanpa jaringan, tanpa file produksi.
"""
import re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from regime.base import Event
from regime.config import RegimeConfig

SRC = open(r"D:/bots/trenches-solana/src/regime/engine.py", encoding="utf-8").read()
CFG = open(r"D:/bots/trenches-solana/src/regime/config.py", encoding="utf-8").read()


def _load_fn(name):
    m = re.search(rf"def {name}.*?\n(?=\ndef |\nclass |\Z)", SRC, re.S)
    assert m, f"{name} tidak ditemukan di engine.py"
    ns = {"Event": Event}
    exec(m.group(0), ns)
    return ns[name]


_floor = _load_fn("_apply_mcap_floor_gate")
_resize = _load_fn("_depth_resize_usd")


# ── gate floor mcap ──────────────────────────────────────────────────────────
def test_k122_floor_blocks_buy_below_floor_all_regimes():
    for rg in ("C_POSTPUMP", "D_MIGRATED", "B_MOMENTUM", "A_EARLY", "DEAD"):
        out = _floor(Event(kind="BUY", price=1.0, usd=100.0, regime=rg),
                     200_000.0, floor_usd=500_000.0)
        assert out.kind == "NOTE" and "floor" in out.msg, (rg, out)
        assert "K122" in out.msg, out.msg


def test_k122_floor_passes_at_and_above_floor():
    ev = Event(kind="BUY", price=1.0, usd=100.0, regime="D_MIGRATED")
    assert _floor(ev, 500_000.0, floor_usd=500_000.0).kind == "BUY"   # tepat di floor
    assert _floor(ev, 499_999.0, floor_usd=500_000.0).kind == "NOTE"  # di bawah
    assert _floor(ev, 1_200_000.0, floor_usd=500_000.0).kind == "BUY"


def test_k122_floor_failopen_and_nonbuy():
    # mcap None → lolos (fail-open, konsisten K37/K44/K90)
    assert _floor(Event(kind="BUY", price=1.0, regime="C_POSTPUMP"),
                  None, floor_usd=500_000.0).kind == "BUY"
    # SELL/NOTE tidak tersentuh meski mcap kecil
    assert _floor(Event(kind="SELL", price=1.0, regime="C_POSTPUMP"),
                  100.0, floor_usd=500_000.0).kind == "SELL"


def test_k122_config_flags():
    cfg = RegimeConfig()
    # [K202 28/11, eksperimen operator 3-7 hari] flag floor+dump OFF sementara.
    assert cfg.mcap_floor_all_regimes is False, "K202: eksperimen floor OFF"
    assert cfg.mcap_floor_usd == 500_000.0
    assert cfg.depth_sizing_enabled is True
    assert "mcap_floor_all_regimes: bool = False" in CFG
    assert "mcap_floor_usd: float = 500_000.0" in CFG
    assert "depth_sizing_enabled: bool = True" in CFG


# ── depth resize ─────────────────────────────────────────────────────────────
def test_k122_resize_caps_impact():
    # liq $50k, cap 0,6% → usd_max = 50000*2*0,6/100 = $600
    assert _resize(1_000.0, 50_000.0, max_impact_pct=0.6) == 600.0
    # usd di bawah cap → tak diubah
    assert _resize(100.0, 50_000.0, max_impact_pct=0.6) == 100.0
    # tepat pada batas → identik
    assert _resize(600.0, 50_000.0, max_impact_pct=0.6) == 600.0


def test_k122_resize_failopen():
    # liq kosong/nol/negatif → usd tak diubah (K33 yang memutuskan)
    assert _resize(1_000.0, None) == 1_000.0
    assert _resize(1_000.0, 0.0) == 1_000.0
    assert _resize(1_000.0, -5.0) == 1_000.0
    assert _resize(0.0, 50_000.0) == 0.0


def test_k122_resize_impact_identity():
    # identitas K33: impact est = usd/(2*liq)*100 selalu <= cap setelah resize
    for liq in (8_000.0, 50_000.0, 250_000.0):
        out = _resize(10_000.0, liq, max_impact_pct=0.6)
        impact = out / (2.0 * liq) * 100.0
        assert impact <= 0.6 + 1e-9, (liq, out, impact)


def test_k122_wiring_present_in_engine():
    # gate dipanggil SEBELUM blok sizing tier K104
    i_floor = SRC.find("_apply_mcap_floor_gate(\n                            ev, st.mcap_usd")
    i_tier = SRC.find("TIER SIZING + TP per mcap entry")
    assert i_floor != -1 and i_tier != -1 and i_floor < i_tier, "urutan gate vs tier"
    # depth resize dipanggil SETELAH tier (call-site, bukan definisi fn) & sebelum K82
    i_resize = SRC.find("_sz_new = _depth_resize_usd(")
    i_k82 = SRC.find("K82 fix: max open positions gate")
    assert i_resize != -1 and i_k82 != -1 and i_resize > i_tier and i_resize < i_k82
    # A_EARLY dikecualikan dari resize
    assert "and ev.regime != \"A_EARLY\"" in SRC


def test_k122_gate_order_floor_note_stops_pipeline():
    # NOTE dari floor berperilaku sama dgn gate lain di chain: is_skip_note +
    # reset strat.pos (dipastikan via blok wiring, bukan simulasi loop penuh)
    block = SRC[SRC.find("# [K122 25/10] FLOOR MCAP GLOBAL"):
                SRC.find("# [K104 23/10] TIER SIZING")]
    assert "is_skip_note = True" in block
    assert "_last_note[token] = ev.msg" in block
    assert "strat.pos = None" in block
    # resize mengupdate ev.usd + ctx + pos (konsistensi entry_usd jurnal)
    block2 = SRC[SRC.find("# [K122 25/10] DEPTH SIZING"):
                 SRC.find("K82 fix: max open positions gate")]
    assert "ev.usd = _sz_new" in block2
    assert 'ctx["entry_usd"] = _sz_new' in block2
    assert "strat.pos.entry_usd = _sz_new" in block2
