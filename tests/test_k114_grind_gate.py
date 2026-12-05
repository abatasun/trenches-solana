# -*- coding: utf-8 -*-
"""K114 tests — anti-grind-down gate C_POSTPUMP (kasus NMD 0xedb515, 24/10).

Latar: detektor distribusi bab 13 (lower-high rising-edge) menghitung rangkaian
rejection beruntun sebagai 1 episode → entry tetap jalan di tengah grind-down.
NMD: 4/6 bar terakhir rejection + dump-bar -24% (close/high 0.757) 1 bar sebelum
entry + close entry di bawah prev-high → K114 wajib memblokir.

Tiga guard:
  (a) reject-window : >=N rejection dalam M bar terakhir (sliding window)
  (b) dump-bar segar: close/high < 0.78 dalam N bar terakhir
  (c) reclaim-confirm (a la flip Unicrit): close >= prev-high x 0.995

Fixtur NMD = bar 4h REAL dari logs/regime_entry_bars/0xedb51558887cc1_1792811259.json
(disclosure: 10 bar REAL, tanpa bar sintetis di jalur keputusan).
"""
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from regime.base import Event
from regime.config import RegimeConfig
from regime.state import Bar4H
from regime.strategies_v2 import PostPumpStrategy

# [REAL] bar 4h NMD — snapshot entry (ts, o, h, l, c, v), file entry_bars bot.
NMD_BARS = [
    (1792670400, 0.000297509709164017, 0.00167682131681403, 0.000291052444105135, 0.00167682131681403, 187827.74022011607),
    (1792684800, 0.00167682131681403, 0.00183636905620751, 0.00144217726578004, 0.00148432011645562, 38298.3487715781),
    (1792699200, 0.00148432011645562, 0.00154366859385526, 0.00139985690538626, 0.0015367861505405, 9374.985491439458),
    (1792713600, 0.0015367861505405, 0.00160873830959075, 0.0015058965175116, 0.00158504721876707, 2998.7893844599757),
    (1792728000, 0.00158504721876707, 0.00158918612935235, 0.00152461282571258, 0.00153092808972741, 3076.5220294201285),
    (1792742400, 0.00153092808972741, 0.00157042632648302, 0.00149789908298007, 0.00150157905126236, 1636.428184522911),
    (1792756800, 0.00150157905126236, 0.00154687110276296, 0.00144819676093727, 0.00146547402184777, 4657.099827085045),
    (1792771200, 0.00146547402184777, 0.00151090505960663, 0.00111037997583752, 0.00114379126431829, 25174.737685266304),
    (1792785600, 0.00114379126431829, 0.00114906861659906, 0.00110150056034453, 0.00114299063033736, 2378.5554906156062),
    (1792800000, 0.00114299063033736, 0.00114636014031494, 0.00108893492082291, 0.00112513416576287, 1970.2982748798556),
]


def _bar(ts, o, h, l, c, v=1000.0):
    return Bar4H(float(ts), float(o), float(h), float(l), float(c), float(v))


def _cfg(**kw):
    base = RegimeConfig(k114_grind_gate=True)
    if kw:
        base = replace(base, **kw)
    return base


def _replay(bars, cfg, mcap=449_677.0):
    """Replay UPTREND warming lalu bars — tiru _new_strategy_warmed tanpa
    menghapus pos (kita mau event BUY/NOTE dari bar TERAKHIR)."""
    s = PostPumpStrategy(cfg, "0xedb51558887cc193", "NMD", 100.0, mcap_usd=mcap)
    for b in bars:
        s.on_bar(b)
    return s


# ── (i) flag induk: default OFF = no-op penuh (rollback 1 flag) ─────────────
def test_k114_default_off_noop():
    cfg = RegimeConfig()
    assert cfg.k114_grind_gate is False
    s = _replay([_bar(*b) for b in NMD_BARS], cfg)
    # tanpa gate, perilaku lama: entry tetap terbentuk di bar terakhir
    assert s.pos is not None, "flag OFF harus no-op (entry NMD tetap jalan)"


# ── (ii) kasus NMD: ketiga guard kena di bar entry ──────────────────────────
def test_k114_nmd_real_bars_blocked():
    s = _replay([_bar(*b) for b in NMD_BARS], _cfg())
    assert s.pos is None, "NMD harus DIBLOK saat k114_grind_gate=True"
    # guard (a): 4/6 rejection dalam window — verifikasi state-nya
    assert sum(s._k114_rejects[-6:]) >= 4, s._k114_rejects
    # guard (b): dump-bar 1792771200 (close/high = 0.757) masih segar (<4h sebelum entry)
    assert 1792771200 in s._k114_dumps
    # guard (c): close 0.00112513 < prev-high 0.00114636 x 0.995
    assert s._k114_prev_high > 0
    assert NMD_BARS[-1][4] < s._k114_prev_high * 0.995


# ── (iii) skenario sehat: entry TETAP jalan (tidak melukai playbook) ────────
def test_k114_healthy_reclaim_entry_survives():
    # bar NMD + bar reclaim sehat: close menembus prev-high (mini-flip)
    bars = [_bar(*b) for b in NMD_BARS]
    px = NMD_BARS[-1][4]
    ph = NMD_BARS[-1][2]
    reclaim = _bar(1792814400, px, ph * 1.02, px, ph * 1.01, 5000.0)
    s = _replay(bars + [reclaim], _cfg())
    assert s.pos is not None, "reclaim sehat tidak boleh diblok K114"


# ── (iv) granular: dump-bar saja cukup memblok; reclaim tanpa dump lolos ────
def test_k114_dump_guard_alone_blocks():
    cfg = _cfg(k114_window_bars=99, k114_reclaim_ratio=0.0)  # matikan (a)+(c)
    bars = [_bar(*b) for b in NMD_BARS]
    s = _replay(bars, cfg)
    assert s.pos is None, "dump-bar segar (b) harus memblok sendirian"


def test_k114_dump_fresh_boundary():
    """[SYNTHETIC up-bars, mekanisme] dump 2 bar lalu = segar (blok);
    3 bar lalu = jadul (lolos). Uji guard langsung, tanpa jalur entry."""
    cfg = _cfg(k114_window_bars=99)  # (a) off
    bars = [_bar(*b) for b in NMD_BARS[:-2]]  # berakhir di bar dump (ts 1792771200)
    s = PostPumpStrategy(cfg, "0xedb51558887cc193", "NMD", 100.0, mcap_usd=449_677.0)
    # up-bar sintetis: close >= prev_high x 0.995 (reclaim) — [SYNTHETIC]
    def _up(ts, prev_high):
        return _bar(ts, prev_high, prev_high * 1.002, prev_high * 0.99, prev_high * 1.0005, 3000.0)
    ts_dump = 1792771200
    b1 = _up(ts_dump + 14400, NMD_BARS[-2][2])
    b2 = _up(ts_dump + 28800, b1.high)
    b3 = _up(ts_dump + 43200, b2.high)
    for b in bars + [b1, b2]:
        s.on_bar(b)
    # dump 2 bar lalu → segar → alasan dump
    r2 = s._k114_blocked(b2)
    assert r2 is not None and "dump" in r2, r2
    # dump 3 bar lalu → jadul → guard diam
    r3 = s._k114_blocked(b3)
    assert r3 is None, r3


def test_k114_reclaim_guard_alone_blocks():
    cfg = _cfg(k114_window_bars=99, k114_dump_close_high_ratio=0.0)  # matikan (a)+(b)
    s = _replay([_bar(*b) for b in NMD_BARS], cfg)
    assert s.pos is None, "no-reclaim (c) harus memblok sendirian"


# ── (v) NOTE message memuat tag K114 (bisa difilter dari jurnal) ────────────
def test_k114_note_message_tagged():
    s = _replay([_bar(*b) for b in NMD_BARS], _cfg())
    assert s.pos is None
    # replay lagi untuk menangkap event (state s di atas sudah konsumsi)
    s2 = PostPumpStrategy(_cfg(), "0xedb51558887cc193", "NMD", 100.0, mcap_usd=449_677.0)
    ev = None
    for b in NMD_BARS:
        e = s2.on_bar(_bar(*b))
        if e is not None:
            ev = e
    assert ev is not None and ev.kind == "NOTE" and "K114" in ev.msg, ev
