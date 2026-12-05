# -*- coding: utf-8 -*-
"""Tes C4 — impact.py (murni, offline, deterministik)."""
import pytest

from regime import abi, impact, money


def w_u(x):
    return format(int(x) % (2 ** 256), "064x")


def w_i(x):
    return format(int(x) % (2 ** 256), "064x")


def v3_log(a0, a1, sqrt, liq, tick, blk=100, tx=0, li=0, topic=None):
    return {"topics": [topic or impact.SWAP_V3_TOPIC],
            "data": "0x" + w_i(a0) + w_i(a1) + w_u(sqrt) + w_u(liq) + w_i(tick),
            "blockNumber": hex(blk), "transactionIndex": hex(tx), "logIndex": hex(li)}


def v4_log(a0, a1, sqrt, liq, tick, fee, blk=100, tx=0, li=0):
    return {"topics": [impact.SWAP_V4_TOPIC, "0x" + "ab" * 32],
            "data": "0x" + w_i(a0) + w_i(a1) + w_u(sqrt) + w_u(liq) + w_i(tick) + w_u(fee),
            "blockNumber": hex(blk), "transactionIndex": hex(tx), "logIndex": hex(li)}


# --------------------------------------------------------------- aritmetika
def test_impact_pct_relasi_r1():
    assert impact.impact_pct(1000, 50000) == money.D("1")
    assert impact.impact_pct(1000, 100000) == money.D("0.5")


def test_impact_pct_fail_closed():
    for dep in (None, 0, -1, ""):
        assert impact.impact_pct(1000, dep) is None
    for notional in (None, 0):
        assert impact.impact_pct(notional, 50000) is None


def test_all_in_cost_pct_fee_default():
    # DEFAULT legs=2 (bolak-balik, kompatibel R1/K33): 0.3 + 2*1 = 2.3
    assert impact.all_in_cost_pct(1000, 50000) == money.D("2.3")
    assert impact.all_in_cost_pct(1000, 50000, "0.5") == money.D("2.5")
    # satu sisi (C4 entry ATAU exit)
    assert impact.all_in_cost_pct(1000, 50000, legs=1) == money.D("1.3")
    assert impact.all_in_cost_pct(1000, None) is None


def test_depth_from_impact_kebalikan():
    assert impact.depth_from_impact(1000, "1") == money.D("50000")
    assert impact.depth_from_impact(1000, 0) is None
    assert impact.depth_from_impact(None, 1) is None


def test_roundtrip_impact_depth_grid():
    usd = ["1", "50", "1000", "25000", "1000000"]
    depth = ["500", "5000", "50000", "1000000", "7.5e8"]
    for u in usd:
        for d in depth:
            imp = impact.impact_pct(u, d)
            back = impact.depth_from_impact(u, imp)
            assert abs(back - money.D(d)) / money.D(d) < money.D("1e-20")


def test_k33_kontinuitas_cap_1_1_ekuivalen_cost_2_5():
    """Cap impact 1,1 % (K33/R1) HARUS setara all-in cost ~2,5 % — jaga kompatibilitas."""
    d = impact.depth_from_impact(1000, "1.1")
    c = impact.all_in_cost_pct(1000, d)
    assert abs(c - money.D("2.5")) < money.D("1e-20")


def test_numerik_sama_dengan_formula_engine_float():
    """C4 tidak boleh mengubah ANGKA keputusan: bandingkan dgn formula engine lama."""
    liq = [5000, 12000.5, 50000, 250000, 1e6]
    for L in liq:
        float_way = 0.3 + 1000.0 / L * 100.0
        ours = impact.all_in_cost_pct(money.D("1000"), money.D(L))
        assert abs(float(ours) - float_way) <= 1e-9 * max(1.0, abs(float_way))


# ------------------------------------------------------------------- dekode
def test_decode_swap_v3_signed():
    s = 12345678901234567890 * 10 ** 6
    d = impact.decode_swap_v3(v3_log(s, -5000 * 10 ** 6, 2 ** 96, 999, -217673))
    assert d["amount0"] == s and d["amount1"] == -5000 * 10 ** 6
    assert d["sqrtPriceX96"] == 2 ** 96 and d["tick"] == -217673 and d["fee"] is None
    assert d["kind"] == "v3"


def test_decode_swap_v4_punya_fee():
    d = impact.decode_swap_v4(v4_log(-100, 200, 2 ** 96 + 7, 5, 42, 3000))
    assert (d["amount0"], d["amount1"], d["tick"], d["fee"]) == (-100, 200, 42, 3000)


def test_decode_swap_pilih_dari_topik():
    assert impact.decode_swap(v3_log(1, -1, 2 ** 96, 1, 0))["kind"] == "v3"
    assert impact.decode_swap(v4_log(1, -1, 2 ** 96, 1, 0, 500))["kind"] == "v4"


def test_decode_swap_data_rusak_ditolak():
    with pytest.raises(ValueError):
        impact.decode_swap_v3({"data": "0x1234", "topics": []})


def test_sort_swaps_urutan_eksekusi():
    a = v3_log(1, -1, 2 ** 96, 1, 0, blk=5, tx=1, li=0)
    b = v3_log(1, -1, 2 ** 96, 1, 0, blk=5, tx=0, li=9)
    c = v3_log(1, -1, 2 ** 96, 1, 0, blk=4, tx=9, li=9)
    out = impact.sort_swaps([impact.decode_swap(x) for x in (a, b, c)])
    assert [x["blockNumber"] for x in out] == [4, 5, 5]
    assert [x["txIndex"] for x in out] == [9, 0, 1]


# --------------------------------------------- impact terealisasi (M2)
def _sq(price_raw, q=2 ** 96):
    """sqrtPriceX96 untuk harga raw tertentu (P_raw = (sqrt/Q96)^2)."""
    return int(money.D(price_raw).sqrt() * money.D(q))


def test_points_from_swaps_buang_swap_pertama():
    s1 = impact.decode_swap(v3_log(1, -1, _sq("1"), 1, 0, blk=1, li=0))
    s2 = impact.decode_swap(v3_log(1, -1, _sq("1.01"), 1, 0, blk=1, li=1))
    s3 = impact.decode_swap(v3_log(1, -1, _sq("1.02"), 1, 0, blk=2, li=0))
    pts = impact.points_from_swaps([s1, s2, s3], ["100", "200", "300"])
    assert len(pts) == 2
    # rantai harga: harga SESUDAH swap ke-i == harga SEBELUM swap ke-(i+1)
    assert pts[0]["px_after"] == pts[1]["px_before"]
    assert pts[0]["px_before"] == money.raw_price_from_sqrt(_sq("1"))
    assert pts[0]["notional_usd"] == money.D("200")


def test_points_from_swaps_panjang_tak_cocok():
    s1 = impact.decode_swap(v3_log(1, -1, _sq("1"), 1, 0, li=0))
    s2 = impact.decode_swap(v3_log(1, -1, _sq("1.01"), 1, 0, li=1))
    with pytest.raises(ValueError):
        impact.points_from_swaps([s1, s2], ["100"])


def test_implied_depths_tepat():
    """Notional $1.000 menggerakkan harga +1,00 % -> kedalaman ~$50.000."""
    p = _sq("1")
    q = _sq("1.01")
    pts = [{"px_before": money.raw_price_from_sqrt(p), "px_after": money.raw_price_from_sqrt(q),
            "notional_usd": money.D("1000")}]
    out = impact.implied_depths(pts)
    imp = abs(money.D(money.raw_price_from_sqrt(q)) / money.D(money.raw_price_from_sqrt(p))
              - 1) * 100
    assert out["n_used"] == 1
    assert abs(out["depth_med"] - impact.depth_from_impact(1000, imp)) < money.D("1e-12")
    assert abs(out["depth_med"] - 50000) / money.D(50000) < money.D("0.002")


def test_implied_depths_buang_datar_dan_nol():
    pts = [{"px_before": money.D("1"), "px_after": money.D("1"), "notional_usd": money.D("1000")},
           {"px_before": money.D("0"), "px_after": money.D("1"), "notional_usd": money.D("1000")},
           {"px_before": money.D("1"), "px_after": money.D("0"), "notional_usd": money.D("1000")}]
    out = impact.implied_depths(pts)
    assert out["n_used"] == 0 and out["n_skip"] == 3 and out["depth_med"] is None


def test_implied_depths_filter_min_notional_dan_target():
    pts = [{"px_before": money.D("1"), "px_after": money.D("1.01"),
            "notional_usd": money.D("10")},
           {"px_before": money.D("1"), "px_after": money.D("1.01"),
            "notional_usd": money.D("1000")},
           {"px_before": money.D("1"), "px_after": money.D("1.10"),
            "notional_usd": money.D("50000")}]
    out = impact.implied_depths(pts, min_notional_usd="500", target_usd="1000")
    assert out["n_used"] == 2
    assert out["notional_at_target"] == money.D("1000")
    assert out["depth_at_target"] == money.D("50000")
    assert out["depth_med"] == (money.D("50000") + out["depth_max"]) / 2


def test_implied_depths_median_tahan_outlier():
    pts = [{"px_before": money.D("1"), "px_after": money.D("1.01"), "notional_usd": money.D("1000")},
           {"px_before": money.D("1"), "px_after": money.D("1.01"), "notional_usd": money.D("1000")},
           {"px_before": money.D("1"), "px_after": money.D("2"), "notional_usd": money.D("1000000")}]
    out = impact.implied_depths(pts)
    assert out["depth_med"] < out["depth_max"]


# ------------------------------------------------------------------ verdict
def test_depth_verdict_sepakat_dan_tidak():
    ok = impact.depth_verdict(money.D("50000"), money.D("60000"), max_dev_pct="50")
    assert ok["ok"] is True and abs(float(ok["dev_pct"]) - 20.0) < 1e-9
    bad = impact.depth_verdict(money.D("50000"), money.D("500"), max_dev_pct="50")
    assert bad["ok"] is False and "dev" in bad["reasons"][0]


def test_depth_verdict_fail_closed_kosong():
    for a, b in ((None, money.D("1")), (money.D("1"), None), (0, money.D("1")),
                 (money.D("1"), 0), (None, None)):
        v = impact.depth_verdict(a, b)
        assert v["ok"] is False and v["reasons"]


def test_impact_verdict_wajib_kedalaman_tervalidasi():
    v = impact.impact_verdict(1000, 50000, cap_pct="1.1")
    assert v["ok"] is False and "tak tervalidasi" in v["reasons"][0]
    v2 = impact.impact_verdict(1000, 50000, cap_pct="1.1",
                               depth_verdict_result={"ok": False, "reasons": ["dev 300%"]})
    assert v2["ok"] is False and "dev 300%" in v2["reasons"]


def test_impact_verdict_cap_entry_dan_exit():
    dv = {"ok": True, "reasons": []}
    dalam = impact.impact_verdict(1000, 200000, cap_pct="1.1", depth_verdict_result=dv)
    assert dalam["ok"] is True and dalam["cost_pct"] == money.D("0.3") + money.D("0.5")
    assert impact.impact_verdict(1000, 200000, cap_pct="1.1", depth_verdict_result=dv,
                                 legs=1)["cost_pct"] == money.D("0.3") + money.D("0.25")
    luar = impact.impact_verdict(1000, 20000, cap_pct="1.1", depth_verdict_result=dv)
    assert luar["ok"] is False and luar["impact_pct"] == money.D("2.5")
    # EXIT memakai notional berbeda (hasil jual), cap sama -> dipanggil dgn notional itu
    keluar = impact.impact_verdict(1600, 200000, cap_pct="1.1", depth_verdict_result=dv)
    assert keluar["ok"] is True and keluar["impact_pct"] == money.D("0.4")


def test_impact_verdict_impact_tak_bisa_dihitung():
    dv = {"ok": True, "reasons": []}
    v = impact.impact_verdict(1000, 0, cap_pct="1.1", depth_verdict_result=dv)
    assert v["ok"] is False and "tak bisa dihitung" in v["reasons"][0]
    v2 = impact.impact_verdict(1000, 50000, cap_pct="0", depth_verdict_result=dv)
    assert v2["ok"] is False


def test_topic_swap_v3_v4_berbeda_dan_sesuai_signature():
    assert impact.SWAP_V3_TOPIC != impact.SWAP_V4_TOPIC
    assert impact.SWAP_V3_TOPIC == "0x" + abi.keccak256(
        b"Swap(address,address,int256,int256,uint160,uint128,int24)").hex()
    assert impact.SWAP_V4_TOPIC == "0x" + abi.keccak256(
        b"Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)").hex()


# ------------------------------------------- observed_impact_pct (impact TERUKUR)
def _pts(pasangan):
    """pasangan = [(notional, harga_sebelum, harga_sesudah), ...]"""
    return [{"notional_usd": money.D(n), "px_before": money.D(a), "px_after": money.D(b)}
            for n, a, b in pasangan]


def test_observed_impact_median_dan_band():
    p = _pts([(1000, 1, "1.01"), (1000, 1, "1.03"), (100, 1, "9"),
              (1000, 1, "1.02")])
    out = impact.observed_impact_pct(p, min_usd="300", max_usd="3000")
    assert out["n_used"] == 3                      # $100 dibuang (di luar band)
    assert out["impact_med"] == money.D("2")       # median 1%,2%,3%
    assert out["notional_med"] == money.D(1000)


def test_observed_impact_at_target_pilih_notional_terdekat():
    p = _pts([(500, 1, "1.01"), (1200, 1, "1.05"), (900, 1, "1.02")])
    out = impact.observed_impact_pct(p, target_usd="1000")
    assert out["n_used"] == 3
    assert out["notional_at_target"] == money.D(900)      # |900-1000| < |1200-1000|
    assert out["impact_at_target"] == money.D("2")


def test_observed_impact_buang_baris_tak_lengkap_dan_datar():
    p = _pts([(1000, 1, "1.01"), (1000, 1, "1")]) + [{"notional_usd": None},
                                                     {"notional_usd": 500, "px_before": 0,
                                                      "px_after": 1}]
    out = impact.observed_impact_pct(p)
    assert out["n_used"] == 1 and out["impact_med"] == money.D("1")
    assert impact.observed_impact_pct([])["impact_med"] is None
