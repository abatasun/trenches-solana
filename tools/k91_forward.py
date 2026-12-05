"""k91_forward.py — READ-ONLY: konfirmasi FORWARD pasca K91 dimatikan (08/10).

Menghitung entry D_MIGRATED sejak <cutoff> (default saat K91 dimatikan) dan memisahkan
kohort yang DULU akan diblokir K91 (vol_ratio<1 atau jam malam) dari yang dulu lolos.
Tujuan: apakah kohort itu tetap untung setelah gate dimatikan -> bukti forward,
bukan retrospektif.

Pakai: python tools/k91_forward.py [--since EPOCH]
"""
import csv
import datetime as dt
import sys
from collections import defaultdict

sys.path.insert(0, "D:/bots/trenches-playbook-bot/tools")
import gate_ablation as ga                                        # noqa: E402
from journal_sidecar import load_corrections, usd_real            # noqa: E402

P = ga.P
CUT_DEFAULT = dt.datetime(2026, 10, 8, 17, 20).timestamp()        # K91 dimatikan


def fnum(s):
    try:
        return float(s)
    except Exception:                                             # noqa: BLE001
        return None


def pairs():
    corr = load_corrections()                            # KOREKSI 09/10: usd -> usd_real
    rows = list(csv.DictReader(open(P, encoding="utf-8-sig")))
    by = defaultdict(list)
    for r in rows:
        by[r["token"]].append(r)
    out = []
    for tok, ev in by.items():
        bs = sorted([e for e in ev if e["event_kind"] == "BUY"],
                    key=lambda x: int(x["ts"]))
        ss = sorted([e for e in ev if e["event_kind"] == "SELL"],
                    key=lambda x: int(x["ts"]))
        if len(bs) != len(ss):
            continue
        for s in ss:
            ts = int(s["ts"])
            prior = [b for b in bs if int(b["ts"]) < ts]
            if not prior:
                continue
            b = prior[-1]
            ets = int(b["ts"])
            h = dt.datetime.fromtimestamp(ets).hour
            vr = fnum(b.get("vol_ratio"))
            out.append({"ets": ets, "lane": b["regime"], "sym": b["symbol"],
                        "vr": vr, "h": h, "usd": usd_real(corr, ts, tok, fnum(s["usd"]) or 0.0),
                        "dh": fnum(b.get("holders_delta")), "mcap": fnum(b.get("mcap_usd")),
                        "k91_blk": (vr is not None and vr < ga.D_MIN_VOL)
                        or h >= ga.NIGHT_START or h < ga.NIGHT_END})
    return out


def stat(g, lbl):
    if not g:
        print("  %-34s (belum ada)" % lbl)
        return
    w = sum(x["usd"] for x in g if x["usd"] > 0)
    l = abs(sum(x["usd"] for x in g if x["usd"] <= 0))
    print("  %-34s n=%-3d PF=%.2f PnL=$%+.0f" % (lbl, len(g), (w / l if l else 99),
                                                 sum(x["usd"] for x in g)))


def main():
    cron = "--cron" in sys.argv
    cut = CUT_DEFAULT
    if "--since" in sys.argv:
        cut = float(sys.argv[sys.argv.index("--since") + 1])
    alltr = pairs()
    tr = [t for t in alltr if t["lane"] == "D_MIGRATED" and t["ets"] >= cut]
    cl = [t for t in alltr if t["lane"] == "C_POSTPUMP" and t["ets"] >= cut]

    def cohort(g, pred):
        return [t for t in g if pred(t)]

    d_blk = cohort(tr, lambda t: t["k91_blk"])
    c_dh0 = cohort(cl, lambda t: t["dh"] is not None and t["dh"] <= 0)
    c_dh1 = cohort(cl, lambda t: t["dh"] is not None and t["dh"] > 0)
    MIN_N = 20
    if cron:
        # DIAM kecuali minimal satu kohort sudah cukup utk disimpulkan
        if max(len(d_blk), len(c_dh0), len(c_dh1)) < MIN_N:
            return
        print("📊 *Konfirmasi FORWARD gate regime* (sejak %s)"
              % dt.datetime.fromtimestamp(cut).strftime("%d/%m %H:%M"))
    else:
        print("FORWARD D_MIGRATED sejak %s (%d trade tuntas)"
              % (dt.datetime.fromtimestamp(cut).strftime("%d/%m %H:%M"), len(tr)))
    stat(tr, "semua D (forward)")
    stat(d_blk, "kohort dulu-DIBLOKIR K91")
    stat(cohort(tr, lambda t: not t["k91_blk"]), "kohort dulu-LOLOS K91")
    if not cron:
        print("\nFORWARD C_POSTPUMP sejak cutoff (%d trade tuntas)" % len(cl))
    stat(c_dh0, "C dh<=0 (dulu-DIBLOKIR K90)")
    stat(c_dh1, "C dh>0 (dulu-DILOLOSKAN K90)")
    stat(cohort(cl, lambda t: t["dh"] is None), "C dh kosong (fail-open)")
    if not cron:
        print("  → jalankan lagi saat n bertambah")


if __name__ == "__main__":
    main()
