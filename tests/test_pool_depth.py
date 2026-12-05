# -*- coding: utf-8 -*-
"""Tes C4 — pool_depth.py (fake client, offline, deterministik)."""
import pytest

from regime import impact, money, pool_depth


def w_i(x):
    return format(int(x) % (2 ** 256), "064x")


def w_u(x):
    return format(int(x) % (2 ** 256), "064x")


ONE = 2 ** 96


def sqrt_for(price):
    """sqrtPriceX96 untuk harga raw `price` (harga = (sqrt/2^96)^2)."""
    with money.localcontext() as ctx:
        ctx.prec = 60
        return int((money.D(price).sqrt()) * money.D(ONE))


def log_v3(amount0, amount1, sqrt, liq=10 ** 18, tick=0, blk=100, tx=0, lg=0):
    data = "0x" + "".join([w_i(amount0), w_i(amount1), w_u(sqrt), w_u(liq), w_i(tick)])
    return {"address": "0x" + "aa" * 20, "data": data, "blockNumber": hex(blk),
            "transactionIndex": hex(tx), "logIndex": hex(lg),
            "topics": ["0x" + impact.SWAP_V3_TOPIC[2:]]}


class FakeClient:
    """`always` = balasan untuk setiap panggilan; `by_fromblock` = balasan per fromBlock."""

    def __init__(self, always=None, by_fromblock=None, err=None):
        self.always = always
        self.by_fromblock = by_fromblock or {}
        self.err = err
        self.calls = []

    def call(self, method, params=None, null_ok=False):
        self.calls.append((method, params))
        if self.err:
            raise self.err
        fb = params[0]["fromBlock"]
        if not fb.startswith("0x"):
            return self.always or []
        return self.by_fromblock.get(int(fb, 16), self.always) or []


class FakePin:
    block_number = 0x1000000          # 16.777.216
    block_tag = hex(0x1000000)


def test_swap_notionals_sisi_quote():
    sw = [{"amount0": 7, "amount1": -5_000_000}]
    n = pool_depth.swap_notionals(sw, base_is_c0=True, dec_quote=6, quote_usd=money.D(1))
    assert n == [money.D("5")]


def test_swap_notionals_saat_base_adalah_c1():
    sw = [{"amount0": 2_000_000, "amount1": -7}]
    n = pool_depth.swap_notionals(sw, base_is_c0=False, dec_quote=6, quote_usd=money.D(1))
    assert n == [money.D("2")]


def test_swap_directions_tanda():
    sw = [{"amount0": 0, "amount1": -5}, {"amount0": 0, "amount1": 5}, {"amount0": 0, "amount1": 0}]
    assert pool_depth.swap_directions(sw, base_is_c0=True) == [-1, 1, 0]


def test_fetch_logs_v3_alamat_dan_topic():
    cli = FakeClient(always=[log_v3(1, -1, ONE)])
    logs, span = pool_depth.fetch_swap_logs(cli, "0x" + "bb" * 20, "v3", pin=FakePin())
    assert len(logs) == 1 and span == pool_depth.SPAN_DEFAULT
    p = cli.calls[0][1][0]
    assert p["address"] == "0x" + "bb" * 20
    assert p["topics"] == [impact.SWAP_V3_TOPIC]
    assert p["fromBlock"] == hex(FakePin.block_number - pool_depth.SPAN_DEFAULT)


def test_fetch_logs_v4_poolmanager_dan_topic1():
    pool = "0x" + "cc" * 32
    cli = FakeClient(always=[log_v3(1, -1, ONE)])
    pool_depth.fetch_swap_logs(cli, pool, "v4", pin=FakePin())
    p = cli.calls[0][1][0]
    assert p["address"] == "0x8366a39cc670b4001a1121b8f6a443a643e40951"
    assert p["topics"] == [impact.SWAP_V4_TOPIC, pool]


def test_fetch_logs_turunkan_span_bila_kosong():
    trot = FakePin.block_number - pool_depth.SPAN_DEFAULT // 5
    cli = FakeClient(by_fromblock={trot: [log_v3(1, -1, ONE)]})
    logs, span = pool_depth.fetch_swap_logs(cli, "0x" + "bb" * 20, "v3", pin=FakePin())
    assert len(logs) == 1 and span == pool_depth.SPAN_DEFAULT // 5
    assert len(cli.calls) == 2


def test_fetch_logs_kosong_semua_span():
    cli = FakeClient()
    logs, span = pool_depth.fetch_swap_logs(cli, "0x" + "bb" * 20, "v3", pin=FakePin())
    assert logs == [] and span is None


def test_fetch_logs_naikkan_error_terakhir():
    cli = FakeClient(err=RuntimeError("hop mati"))
    with pytest.raises(RuntimeError, match="hop mati"):
        pool_depth.fetch_swap_logs(cli, "0x" + "bb" * 20, "v3", pin=FakePin())


def test_fetch_logs_kind_tak_dikenal():
    with pytest.raises(ValueError, match="kind tidak dikenal"):
        pool_depth.fetch_swap_logs(FakeClient(), "0x" + "bb" * 20, "v9")


def test_tanpa_pin_pakai_toBlock_semua():
    cli = FakeClient(always=[log_v3(1, -1, ONE)])
    pool_depth.fetch_swap_logs(cli, "0x" + "bb" * 20, "v3")
    assert cli.calls[0][1][0]["toBlock"] == "latest"


# ---------------------------------------------------------------- depth utama
def _logs_naik(n=3, notional_raw=-1_000_000_000, step="1.01"):
    """n swap SEARAH; harga naik bertahap `step` tiap swap; notional 1.000 USDG.

    Catatan: dec_quote=6 -> 1e9 raw = $1.000 (bukan 1e6 = $1).
    """
    price = money.D(1)
    logs = []
    for i in range(n):
        price = price * money.D(step)
        logs.append(log_v3(10 ** 18, notional_raw, sqrt_for(price), blk=100 + i, lg=i))
    return logs


def test_depth_from_logs_notional_dan_kedalaman():
    assert pool_depth.swap_notionals(impact.sort_swaps(
        [impact.decode_swap(x, "v3") for x in _logs_naik(n=2)]), True, 6,
        money.D(1))[0] == money.D(1000)
    out = pool_depth.depth_from_logs(_logs_naik(), "v3", base_is_c0=True, dec_quote=6,
                                     quote_usd=money.D(1))
    assert out["n_logs"] == 3
    assert out["n_points"] == 2                      # swap pertama dibuang
    assert out["m2"]["n_used"] == 2
    dep = out["m2"]["depth_med"]
    # impact 1% utk $1000 -> depth = 1000*100/(2*1) = 50.000
    assert abs(dep - money.D(50000)) / money.D(50000) < money.D("0.002")
    assert out["obs"]["n_used"] == 2
    assert abs(out["obs"]["impact_med"] - money.D("1.0")) < money.D("0.002")


def test_depth_from_logs_buang_arah_berlawanan():
    logs = _logs_naik(n=3)
    logs[1]["data"] = "0x" + "".join([w_i(10 ** 18), w_i(1_000_000),   # arah dibalik
                                      w_u(sqrt_for(money.D("1.02"))), w_u(10 ** 18), w_i(0)])
    out = pool_depth.depth_from_logs(logs, "v3", base_is_c0=True, dec_quote=6,
                                     quote_usd=money.D(1))
    # pasangan 0-1 arah beda (dibuang), pasangan 1-2 arah beda (dibuang) -> 0 titik
    assert out["n_points"] == 0
    assert out["m2"]["depth_med"] is None


def test_depth_from_logs_band_notional():
    out = pool_depth.depth_from_logs(_logs_naik(n=2, notional_raw=-100_000_000), "v3",
                                     base_is_c0=True, dec_quote=6, quote_usd=money.D(1),
                                     band=("300", "3000"))
    assert out["m2"]["n_used"] == 1                 # $100 tetap di atas min_notional $10
    assert out["obs"]["n_used"] == 0                # tapi di luar band $300-$3.000


def test_depth_report_sepakat():
    out = pool_depth.depth_from_logs(_logs_naik(n=3), "v3", base_is_c0=True,
                                     dec_quote=6, quote_usd=money.D(1))
    rep = pool_depth.depth_report(money.D(200000), out)        # /4 = 50.000 = depth_emp
    assert rep["ok"] is True
    assert abs(rep["dev_pct"]) < money.D("1")
    assert abs(rep["rasio_m2_m1"] - money.D(1)) < money.D("0.02")


def test_depth_report_tak_sepakat():
    out = pool_depth.depth_from_logs(_logs_naik(n=3), "v3", base_is_c0=True,
                                     dec_quote=6, quote_usd=money.D(1))
    rep = pool_depth.depth_report(money.D(1000000), out)       # /4 = 250.000 -> dev -80%
    assert rep["ok"] is False
    assert rep["dev_pct"] < money.D("-50")
    assert "log-swap" in rep["reasons"][0]


def test_depth_report_api_kosong_fail_closed():
    out = pool_depth.depth_from_logs(_logs_naik(n=3), "v3", base_is_c0=True,
                                     dec_quote=6, quote_usd=money.D(1))
    rep = pool_depth.depth_report(None, out)
    assert rep["ok"] is False and rep["gate_pct_at_target"] is None
    assert "API" in rep["reasons"][0]


def test_depth_report_gate_pct_matching_engine():
    """api $1,0e6, target $1.000 -> fee 0,3 + 1000/1e6*100 = 0,4%."""
    out = pool_depth.depth_from_logs(_logs_naik(n=3), "v3", base_is_c0=True, dec_quote=6,
                                     quote_usd=money.D(1))
    rep = pool_depth.depth_report(money.D(1_000_000), out)
    assert abs(rep["gate_pct_at_target"] - money.D("0.4")) < money.D("0.0001")


def test_impact_estimate_entry_dan_exit():
    est = pool_depth.impact_estimate(money.D(1000), money.D(1100), money.D(100000))
    assert abs(est["impact_entry_pct"] - money.D("0.5")) < money.D("0.0001")
    assert abs(est["impact_exit_pct"] - money.D("0.55")) < money.D("0.0001")
    assert abs(est["cost_entry_pct"] - money.D("0.8")) < money.D("0.0001")
    assert abs(est["cost_exit_pct"] - money.D("0.85")) < money.D("0.0001")


def test_impact_estimate_tanpa_kedalaman():
    est = pool_depth.impact_estimate(money.D(1000), money.D(1000), None)
    assert est["depth_usd"] is None
    assert est["impact_entry_pct"] is None and est["cost_exit_pct"] is None


def test_side_base_notionals_dan_arah():
    sw = [{"amount0": 1000, "amount1": -500}, {"amount0": -2000, "amount1": 1000}]
    nq = pool_depth.swap_notionals(sw, True, 6, money.D(1))
    nb = pool_depth.swap_notionals(sw, True, 1, money.D(0.5), side=pool_depth.SIDE_BASE)
    assert nq == [money.D("0.0005"), money.D("0.001")]
    assert nb == [money.D("50"), money.D("100")]
    assert pool_depth.swap_directions(sw, True, side=pool_depth.SIDE_BASE) == [1, -1]
    assert pool_depth.swap_directions(sw, True) == [-1, 1]


def test_depth_side_plan_usdg_eth_other_():
    p = pool_depth.depth_side_plan("usdg", None)
    assert (p["side"], p["dec"], p["unit_usd"], p["err"]) == ("quote", 6, money.D(1), None)
    p = pool_depth.depth_side_plan("eth", None, anchor_eth_usd="2493.77")
    assert (p["side"], p["dec"], str(p["unit_usd"]), p["err"]) == ("quote", 18, "2493.77", None)
    assert pool_depth.depth_side_plan("eth", None)["err"]
    p = pool_depth.depth_side_plan("other", 18, px_api=0.0004329)
    assert (p["side"], p["dec"], p["src"], p["err"]) == ("base", 18, "px_api(pendekatan)", None)
    p = pool_depth.depth_side_plan("other", 18, px_onchain="0.0005", px_api=0.0004)
    assert (p["side"], p["src"]) == ("base", "px_onchain")
    assert pool_depth.depth_side_plan("other", None, px_api=0.0004)["err"]
    assert pool_depth.depth_side_plan("other", 18)["err"]


def test_depth_from_logs_sisi_base_hitung_m2():
    lg = [log_v3(7000, -3000, sqrt_for(1.0), blk=111), log_v3(9000, -4000, sqrt_for(0.9), blk=112)]
    rep = pool_depth.depth_from_logs(lg, "v3", True, 1, money.D(0.5), side=pool_depth.SIDE_BASE)
    assert rep["m2"]["depth_at_target"] is not None or rep["m2"]["depth_med"] is not None


def test_plan_quote_other_dgn_px_api_pakai_sisi_base():
    pl = pool_depth.depth_side_plan("other", 18, None, 0.000115, None)
    assert pl["err"] is None and pl["side"] == pool_depth.SIDE_BASE
    assert pl["src"] == "px_api(pendekatan)" and pl["dec"] == 18
    assert abs(float(pl["unit_usd"]) - 0.000115) < 1e-12


def test_plan_quote_other_dgn_px_onchain_pakai_sisi_base():
    pl = pool_depth.depth_side_plan("other", 6, "0.5", None, None)
    assert pl["err"] is None and pl["side"] == pool_depth.SIDE_BASE
    assert pl["src"] == "px_onchain" and pl["dec"] == 6


def test_plan_quote_other_tanpa_px_tetap_err():
    pl = pool_depth.depth_side_plan("other", 18, None, None, None)
    assert pl["err"] and pl["side"] == pool_depth.SIDE_BASE


def test_plan_eth_tanpa_anchor_err():
    pl = pool_depth.depth_side_plan("eth", 18, None, None, None)
    assert pl["err"] and pl["side"] == pool_depth.SIDE_QUOTE
