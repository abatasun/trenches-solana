"""K188 (27/11): engine instance SOLANA — network switcher, tanpa merusak jalur RH.

Konteks keputusan operator: universe Robinhood cuma 10% layak setup (2/20 pool)
vs Solana 37% — bot regime di-clone ke D:/bots/trenches-solana, network dipilih
via env TRENCHES_NETWORK=solana (RUN_SOLANA.bat). Konsep: gate/strategi SAMA,
lapisan data yang berganti network.

Tes ini mengunci 3 hal yang GAMPANG rusak:
  1. RegimeConfig.network membaca env saat instansiasi (bukan saat import) →
     satu proses bisa diuji tanpa reload.
  2. Kosakata chain TIDAK boleh disatukan: GeckoTerminal/DexScreener pakai
     "solana", gmgn-cli pakai "sol". Bug 27/11 (sebelum deploy): _NET="sol"
     tapi _SOL_NET membandingkan ke "solana" → selalu False → validator alamat
     tetap EVM dan semua pool Solana ditolak sebagai "bukan token".
  3. Default (tanpa env) WAJIB identik dengan perilaku RH live: _SOL_NET False,
     validator EVM 20-byte utuh (K95 tak boleh longgar).
"""
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from regime.config import RegimeConfig  # noqa: E402
from regime import engine as eng  # noqa: E402

SOL_MINT = "So11111111111111111111111111111111111111112"
EVM_TOKEN = "0x" + "a" * 40


# ─────────── 1. cfg.network dari env (instansiasi, bukan import) ───────────
class TestConfigNetwork:
    def test_default_robinhood(self, monkeypatch):
        monkeypatch.delenv("TRENCHES_NETWORK", raising=False)
        assert RegimeConfig().network == "robinhood"

    def test_env_solana(self, monkeypatch):
        monkeypatch.setenv("TRENCHES_NETWORK", "solana")
        assert RegimeConfig().network == "solana"

    def test_env_toleran_spasi_dan_huruf_besar(self, monkeypatch):
        monkeypatch.setenv("TRENCHES_NETWORK", "  SoLaNa ")
        assert RegimeConfig().network == "solana"

    def test_env_asing_jatuh_ke_robinhood(self, monkeypatch):
        # fail-safe: nilai aneh tidak boleh menggeser instance RH diam-diam
        for v in ("", "sol", "base", "ethereum"):
            monkeypatch.setenv("TRENCHES_NETWORK", v)
            assert RegimeConfig().network == "robinhood", v

    def test_explicit_override_menang(self, monkeypatch):
        monkeypatch.setenv("TRENCHES_NETWORK", "solana")
        assert RegimeConfig(network="robinhood").network == "robinhood"


# ─────────── 2. konstanta engine: dua kosakata chain ───────────
def _reload_engine_with(net_env):
    import os
    old = os.environ.get("TRENCHES_NETWORK")
    try:
        if net_env is None:
            os.environ.pop("TRENCHES_NETWORK", None)
        else:
            os.environ["TRENCHES_NETWORK"] = net_env
        return importlib.reload(eng)
    finally:
        if old is None:
            os.environ.pop("TRENCHES_NETWORK", None)
        else:
            os.environ["TRENCHES_NETWORK"] = old


class TestEngineConstants:
    def test_solana_ketiga_konstanta_benar(self):
        m = _reload_engine_with("solana")
        try:
            assert m._NET == "solana"        # id Gecko/DexScreener
            assert m._SOL_NET is True
            assert m._GMGN_CHAIN == "sol"    # argumen --chain gmgn-cli
        finally:
            _reload_engine_with(None)

    def test_default_robinhood_utuh(self):
        m = _reload_engine_with(None)
        assert m._NET == "robinhood"
        assert m._SOL_NET is False
        assert m._GMGN_CHAIN == "robinhood"

    def test_bug_27_11_tidak_kambuh(self):
        # regresi eksplisit: _SOL_NET harus konsisten dgn _NET kanonik
        m = _reload_engine_with("solana")
        try:
            assert not (m._NET == "sol" and m._SOL_NET is False)
        finally:
            _reload_engine_with(None)

    def test_semua_jalur_gmgn_pakai_gmgn_chain(self):
        src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
        assert "enrich_token(token_addr, _GMGN_CHAIN" in src
        assert "is_pre_migration(token, _GMGN_CHAIN)" in src
        assert "_fetch_smartmoney_flow(_GMGN_CHAIN)" in src
        # tidak boleh ada sisa jalur gmgn yang dioper _NET
        assert "enrich_token(token_addr, _NET" not in src
        assert "is_pre_migration(token, _NET)" not in src


# ─────────── 3. validator alamat per network ───────────
class TestIsTokenIdentSolana:
    def test_mint_base58_sah(self):
        assert eng.is_token_ident(SOL_MINT, solana=True) is True
        assert eng.is_token_ident("EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
                                  solana=True) is True

    def test_tolak_alamat_evm(self):
        assert eng.is_token_ident(EVM_TOKEN, solana=True) is False
        # poolId V4 (0x + 64 hex) juga bukan mint
        assert eng.is_token_ident("0x" + "f" * 64, solana=True) is False

    def test_tolak_panjang_salah(self):
        assert eng.is_token_ident(SOL_MINT[:31], solana=True) is False
        assert eng.is_token_ident(SOL_MINT + "A" * 10, solana=True) is False

    def test_tolak_karakter_bukan_base58(self):
        # 0 O I l tidak ada di alfabet base58
        for ch in "0OIl":
            assert eng.is_token_ident("A" * 20 + ch + "B" * 23, solana=True) is False, ch

    def test_none_kosong_tolak(self):
        assert eng.is_token_ident(None, solana=True) is False
        assert eng.is_token_ident("", solana=True) is False


class TestIsTokenIdentRobinhoodTakBerubah:
    def test_evm_20byte_lolos(self):
        assert eng.is_token_ident(EVM_TOKEN, solana=False) is True

    def test_mint_solana_ditolak_di_rh(self):
        assert eng.is_token_ident(SOL_MINT, solana=False) is False

    def test_default_ikut_network_instance(self):
        # tanpa argumen → ikut _SOL_NET modul (instance RH saat suite jalan)
        assert eng.is_token_ident(EVM_TOKEN) is (not eng._SOL_NET)


# ─────────── 4. pacing/backoff Gecko (3 instance berbagi 1 IP) ───────────
class _Resp:
    def __init__(self, payload: bytes):
        self._p = payload

    def read(self):
        return self._p


class _HTTPErr(Exception):
    def __init__(self, code):
        super().__init__(f"HTTP {code}")
        self.code = code


class TestGeckoPacingBackoff:
    def test_retry_saat_429_lalu_sukses(self, monkeypatch):
        calls = {"n": 0}

        def _flaky(req, timeout=None):
            calls["n"] += 1
            if calls["n"] < 3:
                raise _HTTPErr(429)
            return _Resp(b'{"ok": true}')

        monkeypatch.setattr(eng.urllib.request, "urlopen", _flaky)
        monkeypatch.setattr(eng.time, "sleep", lambda s: None)
        monkeypatch.setattr(eng, "_GECKO_MIN_GAP_S", 0.0)
        assert eng._gecko_json("https://x/y") == {"ok": True}
        assert calls["n"] == 3          # 2 gagal + 1 sukses

    def test_error_non_retryable_langsung_naik(self, monkeypatch):
        calls = {"n": 0}

        def _404(req, timeout=None):
            calls["n"] += 1
            raise _HTTPErr(404)

        monkeypatch.setattr(eng.urllib.request, "urlopen", _404)
        monkeypatch.setattr(eng.time, "sleep", lambda s: None)
        monkeypatch.setattr(eng, "_GECKO_MIN_GAP_S", 0.0)
        with pytest.raises(_HTTPErr):
            eng._gecko_json("https://x/y")
        assert calls["n"] == 1          # 404 bukan alasan mengulang

    def test_pace_memberi_jeda_minimum(self, monkeypatch):
        import time as _t
        monkeypatch.setattr(eng, "_GECKO_MIN_GAP_S", 0.15)
        eng._GECKO_LAST[0] = _t.time()
        t0 = _t.time()
        eng._gecko_pace()
        eng._gecko_pace()
        assert _t.time() - t0 >= 0.14

    def test_gagal_setelah_retry_habis_tetap_raise(self, monkeypatch):
        def _always429(req, timeout=None):
            raise _HTTPErr(429)

        monkeypatch.setattr(eng.urllib.request, "urlopen", _always429)
        monkeypatch.setattr(eng.time, "sleep", lambda s: None)
        monkeypatch.setattr(eng, "_GECKO_MIN_GAP_S", 0.0)
        with pytest.raises(_HTTPErr):
            eng._gecko_json("https://x/y", retries=2)


# ─────────── 5. universe MAJOR ikut network ───────────
class TestMajorUniverseNetwork:
    def _fake_ds(self, chain, mcap=2e9, liq=5e7):
        def _f(addr):
            return {"pairs": [{
                "chainId": chain, "marketCap": mcap,
                "liquidity": {"usd": liq}, "pairAddress": "pair-" + addr[:6],
                "baseToken": {"symbol": "T"}, "volume": {"h24": 1e6},
            }]}
        return _f

    def test_solana_pakai_seed_solana(self, monkeypatch):
        from major_dip import universe as U
        seen = []
        monkeypatch.setattr(U, "_gecko_fetch", lambda url, timeout=15: {"data": []})
        monkeypatch.setattr(U, "_get_json", lambda a: (seen.append(a),
                                                      self._fake_ds("solana")(a))[1])
        out = U.discover_major_pools(RegimeConfig(network="solana"))
        assert len(out) == len(U._SOL_SEEDS)
        assert any(u.endswith(U._SOL_SEEDS[0][0]) for u in seen)
        assert not any(u.endswith(U._EVM_SEEDS[0][0]) for u in seen)  # seed RH tak bocor

    def test_robinhood_pakai_seed_evm(self, monkeypatch):
        from major_dip import universe as U
        seen = []
        monkeypatch.setattr(U, "_gecko_fetch", lambda url, timeout=15: {"data": []})
        monkeypatch.setattr(U, "_get_json", lambda a: (seen.append(a),
                                                      self._fake_ds("robinhood")(a))[1])
        out = U.discover_major_pools(RegimeConfig(network="robinhood"))
        assert len(out) == len(U._EVM_SEEDS)
        assert any(u.endswith(U._EVM_SEEDS[0][0]) for u in seen)
        assert not any(u.endswith(U._SOL_SEEDS[0][0]) for u in seen)

    def test_chainId_beda_network_digugurkan(self, monkeypatch):
        from major_dip import universe as U
        monkeypatch.setattr(U, "_gecko_fetch", lambda url, timeout=15: {"data": []})
        # instance Solana, tapi dexscreener bilang pair-nya robinhood → 0
        monkeypatch.setattr(U, "_get_json", self._fake_ds("robinhood"))
        assert U.discover_major_pools(RegimeConfig(network="solana")) == []

    def test_mcap_di_bawah_gate_digugurkan(self, monkeypatch):
        from major_dip import universe as U
        monkeypatch.setattr(U, "_gecko_fetch", lambda url, timeout=15: {"data": []})
        monkeypatch.setattr(U, "_get_json", self._fake_ds("solana", mcap=1e6))
        assert U.discover_major_pools(RegimeConfig(network="solana")) == []

    def test_gecko_gagal_tetap_kembali_seed(self, monkeypatch):
        from major_dip import universe as U

        def _boom(url, timeout=15):
            raise _HTTPErr(429)

        monkeypatch.setattr(U, "_gecko_fetch", _boom)
        monkeypatch.setattr(U, "_get_json", self._fake_ds("solana"))
        out = U.discover_major_pools(RegimeConfig(network="solana"))
        assert len(out) == len(U._SOL_SEEDS)       # degradasi, bukan crash

    def test_pair_base_token_lain_tidak_dipakai(self, monkeypatch):
        """USDC: pair terliquids = PUMP/USDC. Symbol/mcap harus milik USDC."""
        from major_dip import universe as U
        usdc = U._SOL_SEEDS[1][0]
        monkeypatch.setattr(U, "_gecko_fetch", lambda url, timeout=15: {"data": []})

        def _ds(url):
            if not url.endswith(usdc):
                return {"pairs": []}
            return {"pairs": [
                {"chainId": "solana", "marketCap": 9e9, "liquidity": {"usd": 5e7},
                 "pairAddress": "p-pump", "baseToken": {"address": "PUMPmint",
                                                        "symbol": "PUMP"},
                 "volume": {"h24": 1e6}},
                {"chainId": "solana", "marketCap": 5e9, "liquidity": {"usd": 2e6},
                 "pairAddress": "p-usdc", "baseToken": {"address": usdc,
                                                        "symbol": "USDC"},
                 "volume": {"h24": 1e6}},
            ]}

        monkeypatch.setattr(U, "_get_json", _ds)
        out = U.discover_major_pools(RegimeConfig(network="solana"))
        assert len(out) == 1
        assert out[0]["symbol"] == "USDC"          # bukan PUMP
        assert out[0]["pair"] == "p-usdc"
        assert out[0]["mcap"] == 5e9

    def test_seed_mcap_tak_diketahui_tetap_lolos(self, monkeypatch):
        """WSOL: dexscreener marketCap/fdv null → seed blue-chip tetap masuk."""
        from major_dip import universe as U
        sol = U._SOL_SEEDS[0][0]
        monkeypatch.setattr(U, "_gecko_fetch", lambda url, timeout=15: {"data": []})

        def _ds(url):
            if not url.endswith(sol):
                return {"pairs": []}
            return {"pairs": [{"chainId": "solana", "marketCap": None, "fdv": None,
                               "liquidity": {"usd": 1.8e7}, "pairAddress": "p-sol",
                               "baseToken": {"address": sol, "symbol": "SOL"},
                               "volume": {"h24": 1e6}}]}

        monkeypatch.setattr(U, "_get_json", _ds)
        out = U.discover_major_pools(RegimeConfig(network="solana"))
        assert len(out) == 1 and out[0]["symbol"] == "SOL" and out[0]["mcap"] == 0

    def test_bukan_seed_mcap_tak_diketahui_ditolak(self, monkeypatch):
        """Token DINAMIK tanpa mcap/fdv tidak boleh lolos gate $50M."""
        from major_dip import universe as U
        dyn = "DynMint111111111111111111111111111111111111"
        monkeypatch.setattr(U, "_gecko_fetch", lambda url, timeout=15: {"data": [{
            "relationships": {"base_token": {"data": {"id": f"solana_{dyn}"}}},
            "attributes": {"reserve_in_usd": 1e6, "name": "DYN / SOL"},
        }]})

        def _ds(url):
            if not url.endswith(dyn):
                return {"pairs": []}
            return {"pairs": [{"chainId": "solana", "marketCap": None, "fdv": None,
                               "liquidity": {"usd": 1e6}, "pairAddress": "p",
                               "baseToken": {"address": dyn, "symbol": "DYN"},
                               "volume": {"h24": 1e6}}]}

        monkeypatch.setattr(U, "_get_json", _ds)
        assert U.discover_major_pools(RegimeConfig(network="solana")) == []

    def test_token_dinamik_mcap_besar_lolos(self, monkeypatch):
        """Token dinamik dengan mcap nyata >= gate tetap masuk (jalur normal)."""
        from major_dip import universe as U
        dyn = "DynMint222222222222222222222222222222222222"
        monkeypatch.setattr(U, "_gecko_fetch", lambda url, timeout=15: {"data": [{
            "relationships": {"base_token": {"data": {"id": f"solana_{dyn}"}}},
            "attributes": {"reserve_in_usd": 2e6, "name": "DYN2 / SOL"},
        }]})

        def _ds(url):
            if not url.endswith(dyn):
                return {"pairs": []}
            return {"pairs": [{"chainId": "solana", "marketCap": 8e7,
                               "liquidity": {"usd": 2e6}, "pairAddress": "p2",
                               "baseToken": {"address": dyn, "symbol": "DYN2"},
                               "volume": {"h24": 5e6}}]}

        monkeypatch.setattr(U, "_get_json", _ds)
        out = U.discover_major_pools(RegimeConfig(network="solana"))
        assert len(out) == 1 and out[0]["symbol"] == "DYN2" and out[0]["mcap"] == 8e7


# ── Jalur EVM-only dimatikan di instance Solana ──────────────────────────────
class TestJalurEvmDimatikanDiSolana:
    """Instance Solana tidak boleh membakar waktu di jalur on-chain EVM."""

    def test_k173_onchain_candles_digate(self):
        src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
        assert "if not bars and not _SOL_NET:" in src

    def test_shadow_onchain_off_untuk_solana(self):
        src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
        _i = src.index("def run_forever")
        _blk = src[_i:_i + 6000]
        assert "if _SOL_NET:" in _blk
        assert _blk.index("if _SOL_NET:") < _blk.index("build_default_sampler")
        assert "instance solana (K188b)" in _blk

    def test_gmgn_chain_konstanta_terpisah(self):
        """GMGN pakai 'sol'; dexscreener pakai 'solana' — jangan tertukar."""
        src = (ROOT / "src" / "regime" / "engine.py").read_text(encoding="utf-8")
        assert '_GMGN_CHAIN = "sol" if _SOL_NET else _NET' in src
        assert "enrich_token(token_addr, _GMGN_CHAIN" in src
        assert "is_pre_migration(token, _GMGN_CHAIN)" in src


