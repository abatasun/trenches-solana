# -*- coding: utf-8 -*-
"""K166 (11/11): resolve pool ASLI utk token K28 smart-money.

Bug akar: K28 menambah token dgn pool = alamat TOKEN itu sendiri → Gecko 404
→ fetch gagal 30-44x → K46c prune → K28 add lagi (siklus tanpa akhir; celah
K162 SM coverage: 500 token [SM] buta data).

Fix: _resolve_pool_for_token() via DexScreener /tokens/{addr} (pair liquidity
terbesar, liq > 0) SEBELUM add ke universe; resolve gagal = skip cycle ini
saja (bukan prune), K28 menemukannya lagi → resolve dicoba ulang."""
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from regime import engine as eng  # noqa: E402


class _FakeResp:
    def __init__(self, data):
        self._d = data

    def read(self):
        import json
        return json.dumps(self._d).encode()


def test_k166_resolve_pilih_pair_liquidity_terbesar():
    data = {"pairs": [
        {"pairAddress": "0xsmall", "liquidity": {"usd": 100}},
        {"pairAddress": "0xbig", "liquidity": {"usd": 1_500_000}},
        {"pairAddress": "0xtiny", "liquidity": {"usd": 10}},
    ]}
    with patch.object(eng.urllib.request, "urlopen", return_value=_FakeResp(data)):
        assert eng._resolve_pool_for_token("0xabc", "robinhood") == "0xbig"


def test_k166_resolve_liq_nol_menghasilkan_none():
    """Pool $0 tidak boleh jadi pool (zombie prevention)."""
    data = {"pairs": [{"pairAddress": "0xzero", "liquidity": {"usd": 0}}]}
    with patch.object(eng.urllib.request, "urlopen", return_value=_FakeResp(data)):
        assert eng._resolve_pool_for_token("0xabc", "robinhood") is None


def test_k166_resolve_tak_terindeks_none():
    """Token belum terindeks ds (pool baru) → None → K28 skip cycle ini saja."""
    with patch.object(eng.urllib.request, "urlopen",
                      side_effect=Exception("404")):
        assert eng._resolve_pool_for_token("0xabc", "robinhood") is None


def test_k166_resolve_live_cashcat():
    """Live check: token dgn pool dikenal (CASHCAT) → pool yang sama."""
    p = eng._resolve_pool_for_token(
        "0x020bfc650a365f8bb26819deaabf3e21291018b4", "robinhood")
    assert p and p.lower() == "0xa70fc67c9f69da90b63a0e4c05d229954574e313"
