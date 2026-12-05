# -*- coding: utf-8 -*-
"""K109/K110/K111 tests — port guard C ke semua regime + matikan K90/K92.

- K109: fomo band (K37/K44) & cut-loss dini (K45) berlaku di B/D/A via flag config.
- K110: K90 C-quality = no-op (K90_ENABLED=False di engine).
- K111: K92 night gate = no-op (C_NIGHT_ENABLED=False di engine).
Mock-free: fungsi diekstrak dari engine source (pola test_k90/k91), strategi
B/D diuji via objek nyata tanpa engine.
"""
import re, sys, os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from regime.base import Event
from regime.config import RegimeConfig
from regime.state import Bar4H
from regime.strategies_bd import MomentumStrategy, MigratedStrategy
from regime.strategies_v2 import PostPumpStrategy

SRC = open(r"D:/bots/trenches-playbook-bot/src/regime/engine.py", encoding="utf-8").read()
CFG = open(r"D:/bots/trenches-playbook-bot/src/regime/config.py", encoding="utf-8").read()


def _bar(ts, o, h, l, c, v=1000.0):
    return Bar4H(ts, o, h, l, c, v)


# ── K109: fomo gate all-regimes ─────────────────────────────────────────────
def test_k109_fomo_gate_blocks_all_regimes():
    m = re.search(r"def _apply_c_fomo_gate.*?\n(?=def )", SRC, re.S)
    assert m, "fomo gate tidak ditemukan"
    ns = {"Event": Event}
    exec(m.group(0), ns)
    g = ns["_apply_c_fomo_gate"]
    # regime lain + all_regimes=True → diblok
    for rg in ("B_MOMENTUM", "D_MIGRATED", "A_EARLY"):
        out = g(Event(kind="BUY", price=1.0, regime=rg), 150.0, all_regimes=True)
        assert out.kind == "NOTE" and "fomo" in out.msg, (rg, out)
        out = g(Event(kind="BUY", price=1.0, regime=rg), -150.0, all_regimes=True)
        assert out.kind == "NOTE", (rg, out)
        # dalam band → lolos
        assert g(Event(kind="BUY", price=1.0, regime=rg), 50.0, all_regimes=True).kind == "BUY"
    # default (all_regimes=False): non-C tetap lolos (kompatibilitas)
    assert g(Event(kind="BUY", price=1.0, regime="B_MOMENTUM"), 5000.0).kind == "BUY"
    # fail-open tetap: None → lolos
    assert g(Event(kind="BUY", price=1.0, regime="D_MIGRATED"), None, all_regimes=True).kind == "BUY"


def test_k109_config_flags():
    cfg = RegimeConfig()
    assert cfg.night_gate_all_regimes is True
    # [K209 30/11] fomo band dimatikan operator di kedua chain (Δholders stale)
    assert cfg.fomo_band_all_regimes is False
    assert cfg.cutloss_all_regimes is True
    assert "night_gate_all_regimes: bool = True" in CFG
    assert "fomo_band_all_regimes: bool = False" in CFG
    assert "cutloss_all_regimes: bool = True" in CFG


# ── K110: K90 no-op ─────────────────────────────────────────────────────────
def test_k110_k90_disabled_in_source():
    m = re.search(r"^K90_ENABLED\s*=\s*(True|False)", SRC, re.M)
    assert m and m.group(1) == "False", "K110: K90_ENABLED harus False"


# ── K111: night gate no-op ──────────────────────────────────────────────────
def test_k111_night_disabled_in_source():
    m = re.search(r"^C_NIGHT_ENABLED\s*=\s*(True|False)", SRC, re.M)
    assert m and m.group(1) == "False", "K111: C_NIGHT_ENABLED harus False"


# ── K109: cut-loss dini di B & D ────────────────────────────────────────────
def _pump_bars(strat, base=1.0):
    """Bar baseline → pump agar B/D siap entry (dipakai helper masing2)."""
    raise NotImplementedError


def test_k109_cutloss_triggers_in_B():
    """Logika jalur K45 di B — diuji dgn cutloss_enabled=True (K112 default off)."""
    import dataclasses
    cfg = RegimeConfig()
    cfg = dataclasses.replace(cfg, cutloss_enabled=True)
    s = MomentumStrategy(cfg, "0xB", "B", 1000.0)
    s.peak = 1.0
    # entry: close >= peak*0.9
    ev = s.on_bar(_bar(1, 0.95, 0.96, 0.94, 0.95))
    assert ev is not None and ev.kind == "BUY", ev
    # bar +1: naik tipis (MFE < 10%)
    ev = s.on_bar(_bar(2, 0.96, 1.00, 0.95, 0.99))
    assert ev is None
    # bar +2 (bars>=2, MFE ~5% < 10%): low tembus -12% → cut-loss
    cl = 0.95 * (1 - cfg.c_cutloss_exit_pct / 100)
    ev = s.on_bar(_bar(3, 0.99, 1.00, cl * 0.99, cl * 0.995))
    assert ev is not None and ev.kind == "SELL", ev
    assert "cut-loss dini" in ev.msg and "K45/K109" in ev.msg, ev.msg


def test_k109_cutloss_triggers_in_D():
    """Logika jalur K45 di D — diuji dgn cutloss_enabled=True (K112 default off)."""
    import dataclasses
    cfg = RegimeConfig()
    cfg = dataclasses.replace(cfg, cutloss_enabled=True)
    s = MigratedStrategy(cfg, "0xD", "D", 1000.0)
    # anchor migration: bar stabil (range < 70%)
    s.on_bar(_bar(1, 1.00, 1.02, 0.99, 1.00))
    # 3 bar demand (close >= migration*0.95)
    ev = None
    for i in range(3):
        ev = s.on_bar(_bar(2 + i, 1.00, 1.02, 0.99, 1.00))
    assert ev is not None and ev.kind == "BUY", ev
    # bar +1: MFE kecil
    ev = s.on_bar(_bar(10, 1.00, 1.04, 0.99, 1.03))
    assert ev is None
    # bar +2: low tembus -12% → cut-loss (sebelum SL -20%)
    cl = 1.00 * (1 - cfg.c_cutloss_exit_pct / 100)
    ev = s.on_bar(_bar(11, 1.03, 1.04, cl * 0.99, cl * 0.995))
    assert ev is not None and ev.kind == "SELL", ev
    assert "cut-loss dini" in ev.msg and "K45/K109" in ev.msg, ev.msg


def test_k109_cutloss_off_flag():
    """Flag False → perilaku lama (SL regime saja) — jalur rollback."""
    import dataclasses
    cfg = RegimeConfig()
    cfg = dataclasses.replace(cfg, cutloss_all_regimes=False)
    s = MomentumStrategy(cfg, "0xB2", "B", 1000.0)
    s.peak = 1.0
    ev = s.on_bar(_bar(1, 0.95, 0.96, 0.94, 0.95))
    assert ev is not None and ev.kind == "BUY"
    s.on_bar(_bar(2, 0.96, 1.00, 0.95, 0.99))
    cl = 0.95 * (1 - cfg.c_cutloss_exit_pct / 100)
    ev = s.on_bar(_bar(3, 0.99, 1.00, cl * 0.99, cl * 0.995))
    # tanpa cut-loss: B tetap exit via jalur legacy-nya (SL/trailing), TAPI bukan
    # lewat cut-loss dini — cek pesannya, bukan kind-nya.
    assert ev is None or "cut-loss dini" not in ev.msg, ev


def test_k109_cutloss_not_in_A():
    """A_EARLY tidak di-port cut-loss — _manage_early tanpa jalur cut-loss dini."""
    src = open(r"D:/bots/trenches-playbook-bot/src/regime/strategies_v2.py",
               encoding="utf-8").read()
    mg = src[src.index("def _manage_early"):]
    mg = mg[:mg.index("\nclass ") if "\nclass " in mg else len(mg)]
    assert "cutloss_all_regimes" not in mg and "cut-loss dini" not in mg


def test_k112_cutloss_disabled_default():
    """K112: cutloss_enabled=False (default) → TANPA cut-loss dini di C, B, D.
    SL regime + sizing tier K104 yang menjadi jaring risiko (keputusan operator)."""
    cfg = RegimeConfig()
    assert cfg.cutloss_enabled is False
    assert "cutloss_enabled: bool = False" in CFG
    # C: entry lalu turun -12% tanpa +10% → TIDAK ada exit cut-loss
    s = PostPumpStrategy(cfg, "0xCk", "C", 1000.0, mcap_usd=200_000_000.0)
    for i in range(12):
        s.on_bar(_bar(i * 100, 1.0, 1.01, 0.99, 1.0))
    s.on_bar(_bar(10_000, 1.1, 1.5, 1.05, 1.45))
    ev = None
    for i, c in enumerate([1.22, 1.23, 1.24, 1.25]):
        ev = s.on_bar(_bar(20_000 + i * 100, c, c * 1.005, c * 0.99, c))
    assert s.pos is not None
    cl = s.pos.price * (1 - cfg.c_cutloss_exit_pct / 100)
    ev = s.on_bar(_bar(30_000, cl * 1.005, cl * 1.01, cl * 0.99, cl))
    assert ev is None or "cut-loss dini" not in ev.msg, ev


def test_k109_C_still_has_cutloss():
    """Jalur K45 di C tetap ada & berfungsi bila diaktifkan (rollback K112)."""
    import dataclasses
    cfg = RegimeConfig()
    cfg = dataclasses.replace(cfg, cutloss_enabled=True)
    s = PostPumpStrategy(cfg, "0xC", "C", 1000.0, mcap_usd=200_000_000.0)
    for i in range(12):
        s.on_bar(_bar(i * 100, 1.0, 1.01, 0.99, 1.0))
    s.on_bar(_bar(10_000, 1.1, 1.5, 1.05, 1.45))  # pump (MAJOR: 30%)
    ev = None
    for i, c in enumerate([1.22, 1.23, 1.24, 1.25]):
        ev = s.on_bar(_bar(20_000 + i * 100, c, c * 1.005, c * 0.99, c))
    assert s.pos is not None
    # turun -12% tanpa pernah +10% → cut-loss
    cl = s.pos.price * (1 - cfg.c_cutloss_exit_pct / 100)
    ev = s.on_bar(_bar(30_000, cl * 1.005, cl * 1.01, cl * 0.99, cl))
    assert ev is not None and ev.kind == "SELL" and "cut-loss dini" in ev.msg, ev
