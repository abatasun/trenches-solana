# -*- coding: utf-8 -*-
"""K158c — test shadow_dup (bayangan kandidat BUY klon/kembar symbol, log-only).

Kontrak yang diuji (fixture deterministik, NOL network/RPC):
1. observe_buy: flag off → None; tanpa twin → None; twin hidup+older → row
   tercatat dengan field lengkap; twin hanya liq>=5x (tanpa older) → tercatat.
2. dedup re-log: kandidat sama dalam 6j → None (sekali catat).
3. find_twin: lawan mati (bar basi >3 hari) → None; lawan berasal dari
   alamat self → diabaikan; symbol pendek/None → None.
4. Fail-open: state lawan rusak → tetap None tanpa exception.
5. NOL efek keputusan: PATH jsonl di tmp_path, engine tak tersentuh.
"""
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(r"D:/bots/trenches-playbook-bot")
SRC = str(ROOT / "src")


@pytest.fixture()
def mod(tmp_path, monkeypatch):
    if SRC not in sys.path:
        sys.path.insert(0, SRC)
    from regime import shadow_dup as m
    monkeypatch.setattr(m, "PATH", tmp_path / "regime_shadow_dup.jsonl")
    monkeypatch.setattr(m, "STATE_DIR", tmp_path / "regime_state")
    m.reset_cache()
    return m


class Cfg:
    shadow_dup_enabled = True


class St:
    """Stub TokenState minimum (duck-typed, tanpa dataclass engine)."""

    def __init__(self, token, symbol, created=None, liq=0.0, bars=None, mcap=0.0):
        self.token = token
        self.symbol = symbol
        self.pool_created_ts = created
        self.liquidity_usd = liq
        self.bars_4h = bars or []
        self.mcap_usd = mcap


def _state_file(dirp: Path, addr: str, symbol: str, created: float,
                liq: float, last_bar_ts: float):
    dirp.mkdir(parents=True, exist_ok=True)
    (dirp / f"{addr}.json").write_text(json.dumps({
        "token": addr, "symbol": symbol, "pool_created_ts": created,
        "liquidity_usd": liq,
        "bars_4h": [[last_bar_ts - 14400, 1, 1, 1, 1.0, 10.0],
                    [last_bar_ts, 1, 1, 1, 1.0, 10.0]],
    }), encoding="utf-8")


NOW = 1_794_000_000.0
ALIVE_TS = NOW - 3600.0        # bar 1 jam lalu = hidup
DEAD_TS = NOW - 10 * 24 * 3600.0  # bar 10 hari lalu = mati
TWIN = "0x" + "aa" * 20
SELF = "0x" + "bb" * 20


# ---------------------------------------------------------------- 1
def test_flag_off_returns_none(mod, tmp_path):
    c = Cfg()
    c.shadow_dup_enabled = False
    st = St(SELF, "FOO", created=NOW, liq=100.0)
    assert mod.observe_buy(c, st, "0xbb11", "FOO", "B_MOMENTUM",
                           ts=NOW) is None
    assert not (tmp_path / "regime_shadow_dup.jsonl").exists()


def test_no_twin_returns_none(mod, tmp_path):
    st = St(SELF, "UNIQUE", created=NOW, liq=100.0)
    row = mod.observe_buy(Cfg(), st, "0xbb11", "UNIQUE", "B_MOMENTUM", ts=NOW)
    assert row is None
    assert not (tmp_path / "regime_shadow_dup.jsonl").exists()


def test_twin_older_alive_logged(mod, tmp_path):
    # twin dibuat LEBIH AWAL, masih hidup → kandidat klon tercatat
    _state_file(tmp_path / "regime_state", TWIN, "FOO",
                created=NOW - 86400, liq=100.0, last_bar_ts=ALIVE_TS)
    st = St(SELF, "FOO", created=NOW, liq=50.0)
    row = mod.observe_buy(Cfg(), st, "0xbb11", "FOO", "B_MOMENTUM",
                          vr=0.9, ev_price=0.001, ts=NOW)
    assert row is not None
    assert row["event"] == "DUP"
    assert row["token16"] == "0xbb11"
    assert row["twin16"] == TWIN[:16]
    assert row["twin_older"] is True and row["twin_alive"] is True
    assert "older" in row["reason"]
    assert row["entry_px"] == pytest.approx(0.001)
    lines = (tmp_path / "regime_shadow_dup.jsonl").read_text(
        encoding="utf-8").strip().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["token16"] == "0xbb11"


def test_twin_liq_ratio_only_logged(mod, tmp_path):
    # twin TIDAK lebih tua tapi likuid 10x → dominan, tercatat
    _state_file(tmp_path / "regime_state", TWIN, "BAR",
                created=NOW + 3600, liq=10_000.0, last_bar_ts=ALIVE_TS)
    st = St(SELF, "BAR", created=NOW, liq=800.0)
    row = mod.observe_buy(Cfg(), st, "0xbb11", "BAR", "D_MIGRATED", ts=NOW)
    assert row is not None
    assert row["twin_older"] is False
    assert row["twin_liq_ratio"] >= 5.0
    assert "liq5x" in row["reason"]


# ---------------------------------------------------------------- 2
def test_relog_dedup_within_window(mod, tmp_path):
    _state_file(tmp_path / "regime_state", TWIN, "FOO",
                created=NOW - 86400, liq=100.0, last_bar_ts=ALIVE_TS)
    st = St(SELF, "FOO", created=NOW, liq=50.0)
    r1 = mod.observe_buy(Cfg(), st, "0xbb11", "FOO", "B_MOMENTUM", ts=NOW)
    r2 = mod.observe_buy(Cfg(), st, "0xbb11", "FOO", "B_MOMENTUM",
                         ts=NOW + 3600)  # 1 jam kemudian < 6j
    assert r1 is not None and r2 is None
    r3 = mod.observe_buy(Cfg(), st, "0xbb11", "FOO", "B_MOMENTUM",
                         ts=NOW + 7 * 3600)  # > 6j → log lagi
    assert r3 is not None


# ---------------------------------------------------------------- 3
def test_dead_twin_ignored(mod, tmp_path):
    # twin bar terakhir 10 hari lalu → dianggap mati, tak dicatat
    _state_file(tmp_path / "regime_state", TWIN, "FOO",
                created=NOW - 86400, liq=100.0, last_bar_ts=DEAD_TS)
    st = St(SELF, "FOO", created=NOW, liq=50.0)
    assert mod.observe_buy(Cfg(), st, "0xbb11", "FOO", "B_MOMENTUM",
                           ts=NOW) is None


def test_self_file_not_twin(mod, tmp_path):
    # state dengan alamat SAMA dgn self → diabaikan walau symbol cocok
    _state_file(tmp_path / "regime_state", SELF, "FOO",
                created=NOW - 86400, liq=100.0, last_bar_ts=ALIVE_TS)
    st = St(SELF, "FOO", created=NOW, liq=50.0)
    assert mod.observe_buy(Cfg(), st, SELF, "FOO", "B_MOMENTUM",
                           ts=NOW) is None


def test_short_or_missing_symbol_ignored(mod):
    st = St(SELF, "", created=NOW, liq=50.0)
    assert mod.observe_buy(Cfg(), st, "0xbb11", "", "B_MOMENTUM",
                           ts=NOW) is None
    st2 = St(SELF, "X", created=NOW, liq=50.0)
    assert mod.observe_buy(Cfg(), st2, "0xbb11", "X", "B_MOMENTUM",
                           ts=NOW) is None  # 1 char = terlalu pendek


# ---------------------------------------------------------------- 4
def test_fail_open_on_corrupt_state(mod, tmp_path):
    d = tmp_path / "regime_state"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{TWIN}.json").write_text("{rusak", encoding="utf-8")
    st = St(SELF, "FOO", created=NOW, liq=50.0)
    # tidak raise, dan karena satu-satunya twin rusak → None
    assert mod.find_twin("FOO", SELF, NOW, 50.0,
                         states_dir=d) is None


def test_find_twin_pure_interface(mod, tmp_path):
    # find_twin terpakai langsung (tanpa observe) — interface pure utk report tool
    _state_file(tmp_path / "regime_state", TWIN, "FOO",
                created=NOW - 86400, liq=500.0, last_bar_ts=ALIVE_TS)
    t = mod.find_twin("FOO", SELF, NOW, 50.0,
                      states_dir=tmp_path / "regime_state", ts=NOW)
    assert t is not None and t["token"] == TWIN
    assert t["older"] is True and t["alive"] is True
    assert t["liq_ratio"] == pytest.approx(10.0)
