# -*- coding: utf-8 -*-
"""K71f regression: sinyal #2 early-launch burst-buy insider.

STATUS 09/10: SKIP ber-alasan. `insider_sniper_tick.py` — runner yang
mengimplementasikan burst (>=2 BUY/15 mnt, token age <24j) — SUDAH DI-RETIRE:
tidak ada di `src/follower/` (hanya paper_follower.py + insider_sniper.py) dan
`grep -r "burst|EARLY-LAUNCH" src/` = 0 hit. Arsip:
`.cursor/projects/empty-window/trenches-playbook-bot/data/retired/insider_sniper_tick.py.retired`.

Tes ini tetap dipertahankan (bukan dihapus) supaya: kalau sinyal #2 dihidupkan
lagi, tesnya otomatis aktif. JANGAN di-skip-silent: alasan dicetak di output.

Pola asal (docstring lama): burst >=2 BUY token sama dalam 15 menit + token
age <24j → posisi + alert (kasus 0x30adf61f OPEN 4x/12m, ORBIO 8x/2m,
tercatat +185,7%).
"""
import os

import pytest

ACTIVE = r"D:/bots/trenches-playbook-bot/src/follower/insider_sniper_tick.py"
RETIRED = (r"D:/bots/trenches-playbook-bot/"
           r"data/retired/insider_sniper_tick.py.retired")
SKIP_REASON = ("insider_sniper_tick.py tidak ada di fleet aktif (di-retire; "
               f"arsip {RETIRED}) — sinyal #2 burst K71f tidak dijalankan")


def _src() -> str:
    if not os.path.exists(ACTIVE):
        pytest.skip(SKIP_REASON)
    return open(ACTIVE, encoding="utf-8", errors="ignore").read()


def test_burst_signal_implemented():
    src = _src()
    assert "EARLY-LAUNCH" in src, "sinyal #2 burst hilang"
    assert "len(burst) >= 2" in src, "threshold burst >=2 hilang"
    assert "pair_age_h < 24" in src, "usia token <24j hilang"
    assert "burst_fired" in src, "dedupe burst hilang"


def test_burst_window_15m():
    src = _src()
    assert "900" in src, "window 15 menit (900s) hilang"
