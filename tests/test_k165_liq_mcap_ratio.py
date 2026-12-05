# -*- coding: utf-8 -*-
"""K165 (11/11): liq_mcap_ratio di entry_ctx (rekomendasi artikel scanner —
preset "Liquidity/Market Cap >= 5%"). LOG-ONLY: masuk entry_ctx_json di baris
SELL; tanpa gate. Uji OOS nanti sebelum dipromosi."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from regime.engine import entry_ctx_snapshot, _ENTRY_CTX_KEYS  # noqa: E402


def test_k165_liq_mcap_ratio_masuk_snapshot():
    snap = entry_ctx_snapshot({"mcap_usd": 1_000_000, "liq_mcap_ratio": 6.5})
    assert snap.get("liq_mcap_ratio") == 6.5


def test_k165_liq_mcap_ratio_none_dibuang():
    """Fail-open: ctx tanpa ratio (fetch gagal) → kolom kosong, bukan nilai palsu."""
    snap = entry_ctx_snapshot({"mcap_usd": 1_000_000, "liq_mcap_ratio": None})
    assert "liq_mcap_ratio" not in snap


def test_k165_kunci_terdaftar():
    assert "liq_mcap_ratio" in _ENTRY_CTX_KEYS


def test_k165_bulat_4_desimal():
    snap = entry_ctx_snapshot({"liq_mcap_ratio": 6.123456789})
    assert snap["liq_mcap_ratio"] == round(6.123456789, 4)
