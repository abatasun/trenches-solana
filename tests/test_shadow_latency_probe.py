# -*- coding: utf-8 -*-
"""Tes deterministik D1 — shadow_latency_probe (fixture, tanpa jaringan/bot).

Skenario: token A entry 1e-6/mcap 100k -> sweep1 netral -> sweep2 mcap 87k
(live -13% = breach cut) -> engine exit (SELL -27,1%) di sweep3.
Harapan: breach tercatat di sweep2 (ts 1200, pct -13,0), close di sweep3
dgn delta = -14,1 pp, latency 5,0 menit; token B (live -5%) tidak pernah breach.
"""
import importlib.util, json, os, shutil, sys, tempfile, csv, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TMP = tempfile.mkdtemp(prefix="shadow_probe_test_")
SD = os.path.join(TMP, "logs", "regime_state")
os.makedirs(SD, exist_ok=True)
J = os.path.join(TMP, "logs", "regime_journal.csv")
PR = os.path.join(TMP, "logs", "shadow_latency_probe.jsonl")
SF = os.path.join(TMP, "logs", "shadow_latency_state.json")
_ENV_KEYS = ("REGIME_ROOT", "SHADOW_STATE_DIR", "SHADOW_JOURNAL", "SHADOW_PROBE_PATH", "SHADOW_PROBE_STATE")
_ENV_OLD = {k: os.environ.get(k) for k in _ENV_KEYS}
os.environ.update({"REGIME_ROOT": TMP, "SHADOW_STATE_DIR": SD, "SHADOW_JOURNAL": J,
                   "SHADOW_PROBE_PATH": PR, "SHADOW_PROBE_STATE": SF})
A = "0x" + "a" * 40
B = "0x" + "b" * 40
FAIL = []
ENTRY = {A: (1e-06, 100000.0), B: (2e-06, 200000.0)}


def state(tok, sym, mcap, reg="C_POSTPUMP"):
    """Tulis state fixture: bar_c konsisten dgn mcap (proxy <-> bar harus cocok)."""
    px, em = ENTRY[tok]
    bar_c = px * (mcap / em)
    json.dump({"symbol": sym, "strategy_regime": reg, "mcap_usd": mcap, "liquidity_usd": 50000,
               "bars_4h": [[1791518400, bar_c, bar_c, bar_c, bar_c, 1000.0]],
               "strategy_pos": {"price": px, "tp_px": px * 1.4, "sl_px": px * 0.65,
                                "trail_pct": 0.2, "trail_peak": px, "bars": 3, "mfe_pct": 3.0}},
              open(os.path.join(SD, tok + ".json"), "w", encoding="utf-8"))


with open(J, "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["ts", "token", "symbol", "event_kind", "price", "usd", "outcome_pct", "msg", "mcap_usd"])
    w.writerow([1000, A, "AAA", "BUY", "0.000001", "", "", "entry C", 100000])
    w.writerow([1000, B, "BBB", "BUY", "0.000002", "", "", "entry C", 200000])

state(A, "AAA", 100000)
state(B, "BBB", 200000)

spec = importlib.util.spec_from_file_location("slp", os.path.join(ROOT, "tools", "shadow_latency_probe.py"))
slp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(slp)

r1, c1, _ = slp.snapshot(now=1000)
state(A, "AAA", 87000)   # -13% vs entry mcap
r2, c2, _ = slp.snapshot(now=1200)
FB_OPEN = json.load(open(SF, encoding="utf-8"))["first_breach"]     # A masih terbuka di titik ini
os.remove(os.path.join(SD, A + ".json"))          # engine exit A
with open(J, "a", encoding="utf-8-sig", newline="") as fh:
    csv.writer(fh).writerow([1500, A, "AAA", "SELL", "0.000000729", "-271.0", "-27.1",
                             "cut-loss dini 12% (MFE 2%<10% setelah 2 bar)", ""])
r3, c3, _ = slp.snapshot(now=1500)


def ck(name, cond, got=""):
    print(("PASS " if cond else "FAIL ") + name + f"  -> {got}")
    if not cond:
        FAIL.append(name)


ck("sweep1: 2 probe, tanpa breach", len(r1) == 2 and not any(x["would_cut"] for x in r1),
   f"n={len(r1)} cut={sum(x['would_cut'] for x in r1)}")
a2 = [x for x in r2 if x["token16"] == A[:16]][0]
ck("sweep2: live_pct == -13.0", abs(a2["live_pct"] - (-13.0)) < 0.01, a2["live_pct"])
ck("sweep2: would_cut=1 utk A (bars>=2,mfe<10)", a2["would_cut"] == 1, a2["would_cut"])
ck("sweep2: would_sl/trail TIDAK nyala", a2["would_sl"] == 0 and a2["would_trail"] == 0,
   f"sl={a2['would_sl']} tr={a2['would_trail']}")
ck("proksi mcap vs bar_c konsisten (dev 0)", a2["dev_pp"] == 0.0, a2["dev_pp"])
b2 = [x for x in r2 if x["token16"] == B[:16]][0]
ck("token B tidak breach", b2["would_cut"] == 0 and b2["would_sl"] == 0, b2["would_cut"])
ck("sweep3: 1 close terdeteksi", len(c3) == 1, len(c3))
if c3:
    c = c3[0]
    ck("close: tag benar", c["tag"].startswith("cut-loss dini 12%"), c["tag"])
    ck("close: fill == -27.1", abs(c["fill_pct"] - (-27.1)) < 1e-6, c["fill_pct"])
    ck("close: breach_pct == -13.0", abs(c["cut_breach_pct"] - (-13.0)) < 0.01, c["cut_breach_pct"])
    ck("close: delta == -14.1 pp", abs(c["cut_delta_pp"] - (-14.1)) < 0.02, c["cut_delta_pp"])
    ck("close: latency == 5.0 menit", abs(c["cut_latency_min"] - 5.0) < 1e-6, c["cut_latency_min"])
    ck("close: usd == -271.0 (cash flow nyata)", c["usd"] == -271.0, c["usd"])
n = sum(1 for _ in open(PR, encoding="utf-8"))
ck("jsonl append: 2+2+(1 probe+1 close) = 6 baris", n == 6, n)
fb = json.load(open(SF, encoding="utf-8"))["first_breach"]
ck("state saat A terbuka: first_breach cut_ts == 1200", FB_OPEN.get(A[:16], {}).get("cut_ts") == 1200,
   FB_OPEN.get(A[:16]))
ck("state: first_breach A dipangkas stlh dipasangkan (anti-tumbuh)", fb.get(A[:16]) is None, fb.get(A[:16]))
ck("state file: token B tanpa breach", fb.get(B[:16], {}).get("cut_ts") is None, fb.get(B[:16]))

# ---- E1 HARDENING: state rusak / anti-tumpuk (lock) / liveness — kritis utk unattended 1-2 minggu
CK = os.path.join(TMP, "logs", "shadow_latency_probe.lock")
open(SF, "w", encoding="utf-8").write('{"ts": 1, "open": {"x": ')        # JSON terpotong
r4, c4, _ = slp.snapshot(now=1800)
ck("state RUSAK: snapshot tetap jalan (fallback, tidak mati)", len(r4) == 1, f"n={len(r4)}")
ck("state RUSAK: backup .corrupt_* dibuat",
   any(".corrupt_" in f for f in os.listdir(os.path.join(TMP, "logs"))))
ck("state RUSAK: state baru valid & atomik (tanpa .tmp sisa)",
   json.load(open(SF, encoding="utf-8"))["ts"] == 1800 and not os.path.exists(SF + ".tmp"))
l1 = slp._Lock(path=CK, stale=900)
ck("lock: akuisisi pertama OK", l1.__enter__() is True)
ck("lock: proses/tumpuk ke-2 DITOLAK (anti-append ganda)", slp._Lock(path=CK, stale=900).__enter__() is False)
l1.__exit__()
l3 = slp._Lock(path=CK, stale=900)
ok3 = l3.__enter__() is True
l3.__exit__()
ck("lock: setelah dilepas bisa diambil lagi & file dibersihkan",
   ok3 and not os.path.exists(CK))
open(CK, "w", encoding="utf-8").write("999")                             # lock yatim (proses dibunuh)
os.utime(CK, (time.time() - 1000, time.time() - 1000))                   # lock basi
l4 = slp._Lock(path=CK, stale=900)
ok4 = l4.__enter__() is True
l4.__exit__()
ck("lock: lock BASI (>900s, proses dibunuh) diambil alih otomatis", ok4)
spec2 = importlib.util.spec_from_file_location("slr", os.path.join(ROOT, "tools", "shadow_latency_report.py"))
slr = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(slr)
N = 2_000_000_000.0
lva = slr.liveness([{"ts": N - 3600}, {"ts": N - 1800}, {"ts": N - 60}], now=N)
ck("liveness: 3 sweep / age 1 mnt -> hidup", lva["n_sweeps"] == 3 and abs(lva["age_min"] - 1) < 0.01
   and lva["stalled"] is False, lva["age_min"])
lvb = slr.liveness([{"ts": N - 4000}], now=N)
ck("liveness: sweep terakhir 66 mnt -> STALLED (memicu alert cron)", lvb["stalled"] is True, lvb["age_min"])
ck("liveness: tanpa data -> None", slr.liveness([]) is None)
# ---- GUARD UNIT di close pairing: harga exit JUNK tak boleh menodai delta pp (kasus CREORA)
C = "0x" + "c" * 40
ENTRY[C] = (1e-06, 100000.0)
state(C, "CCC", 100000)
os.remove(os.path.join(SD, C + ".json"))                 # engine exit C
with open(J, "a", encoding="utf-8-sig", newline="") as fh:
    csv.writer(fh).writerow([1800, C, "CCC", "SELL", "0.000000000001", "-999.98", "-99.98",
                             "cut-loss dini 12% (unit exit rusak)", ""])
pj = {"open": {C[:16]: {"sym": "CCC", "regime": "C_POSTPUMP", "lane": "main",
                        "entry_px": 1e-06, "bars": 3}},
      "first_breach": {C[:16]: {"cut_ts": 1200, "cut_pct": -13.0, "sl_ts": 1200, "sl_pct": -13.0}}}
rJ, cJ, _ = slp.snapshot(now=2400, prev=pj)
ck("junk exit: 1 close terdeteksi", len(cJ) == 1, len(cJ))
if cJ:
    j = cJ[0]
    ck("junk exit: DITANDAI suspect=1", j["suspect"] == 1, j.get("ratio"))
    ck("junk exit: ratio ~1e-6 (di luar band 50x)", j["ratio"] < 1.0 / 50.0, j["ratio"])
    ck("junk exit: delta harga DITEKAN (tak ada cut_delta_pp)", "cut_delta_pp" not in j and j.get("cut_delta_suppressed") == 1)
    ck("junk exit: LATENSI waktu tetap sah (=10 mnt)", abs(j.get("cut_latency_min", -1) - 10.0) < 1e-6, j.get("cut_latency_min"))
    ck("junk exit: entry_px ikut terekam utk audit", j.get("entry_px") == 1e-06, j.get("entry_px"))
ck("close normal: suspect=0 (kontrol)", c3[0]["suspect"] == 0, c3[0].get("ratio"))

shutil.rmtree(TMP, ignore_errors=True)
for _k, _v in _ENV_OLD.items():          # jangan bocorkan env fixture ke tes lain
    if _v is None:
        os.environ.pop(_k, None)
    else:
        os.environ[_k] = _v


def test_shadow_latency_probe_flow():
    """Gerbang pytest: seluruh alur fixture + hardening D1 di atas harus PASS."""
    assert not FAIL, "gagal: " + ", ".join(FAIL)


if __name__ == "__main__":
    print(f"\n=== {len(FAIL)} FAIL ===" if FAIL else "\n=== SEMUA PASS ===")
    raise SystemExit(1 if FAIL else 0)
