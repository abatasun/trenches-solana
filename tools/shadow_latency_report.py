# -*- coding: utf-8 -*-
"""D1 — SHADOW LATENCY REPORT (read-only). Audit nilai latensi deteksi exit.

Baca logs/shadow_latency_probe.jsonl (dari shadow_latency_probe.py) →
  * validasi proksi harga: median |live_pct - bar_pct|
  * per TAG exit: n, avg fill%, avg breach% (live-check), avg delta pp,
    median latency (menit), counterfactual $ (10 x breach_pct, krn usd=1000xpct/100)
  * split OOS per bulan
Plus blok RETRO (jurnal, tanpa probe): trailing 15% (bar) vs K85 (live) dll.

Pakai: python tools/shadow_latency_report.py [--min-n 3]
Exit code 1 bila proksi gagal validasi (median dev > 3 pp).
"""
from __future__ import annotations
import argparse, csv, json, os, re, statistics as st, time, datetime as dt, collections as C

ROOT = os.environ.get("REGIME_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE = os.environ.get("SHADOW_PROBE_PATH") or os.path.join(ROOT, "logs", "shadow_latency_probe.jsonl")
JOURNAL = os.environ.get("SHADOW_JOURNAL") or os.path.join(ROOT, "logs", "regime_journal.csv")
STATEF = os.environ.get("SHADOW_PROBE_STATE") or os.path.join(ROOT, "logs", "shadow_latency_state.json")


def load_probe():
    if not os.path.exists(PROBE):
        return []
    out = []
    with open(PROBE, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def month(ts):
    return dt.datetime.fromtimestamp(float(ts)).strftime("%Y-%m")


STALL_MIN = float(os.environ.get("SHADOW_STALL_MIN", "30"))


def liveness(probes, now=None):
    """Coverage probe: apakah recorder masih hidup? (murni, tanpa I/O -> bisa dites)

    Return dict: last_ts, age_min, n_sweeps, span_h, per_day {tgl: sweep unik},
    per_day_rows {tgl: baris}, stalled(bool), idle(bool).

    FIX 09/11: jsonl hanya berisi baris saat ADA posisi terbuka. Bot flat >STALL_MIN
    = jsonl diam = dulu false-alarm 'STALLED' padahal cron */5 tetap jalan.
    Kini: caller boleh injeksi beat (last_probe_ts dari state.json, ditulis tiap sweep
    apapun isi rows) via probe ts sintetis -> stalled dihitung dari beat, idle ditandai.
    """
    ts = sorted(r["ts"] for r in probes if r.get("ts"))
    if not ts:
        return None
    age = ((now if now is not None else time.time()) - ts[-1]) / 60.0
    uniq = sorted(set(ts))
    per_day = C.Counter(dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d") for t in uniq)
    per_day_rows = C.Counter(dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d") for t in ts)
    return {"last_ts": ts[-1], "age_min": age, "n_sweeps": len(uniq), "n_rows": len(ts),
            "span_h": (ts[-1] - ts[0]) / 3600.0 if len(ts) > 1 else 0.0,
            "per_day": dict(sorted(per_day.items())),
            "per_day_rows": dict(sorted(per_day_rows.items())), "stalled": age > STALL_MIN,
            "idle": age > STALL_MIN}


def recorder_beat(now=None):
    """Beat recorder terakhir dari shadow_latency_state.json (last_probe_ts).

    Ditulis probe tiap sweep (meski nol posisi) -> sumber kehidupan recorder yg benar.
    Return float ts atau None (file rusak/hilang = recorder memang bermasalah).
    """
    try:
        d = json.load(open(STATEF, encoding="utf-8"))
        b = d.get("last_probe_ts") or d.get("ts")
        return float(b) if b else None
    except Exception:
        return None


def _excluded():
    """data_row yang dikarantina sidecar (unit-mismatch/phantom) -> jangan dihitung."""
    p = os.environ.get("SHADOW_CORRECTIONS") or os.path.join(ROOT, "logs", "regime_journal_corrections.csv")
    ex = set()
    try:
        with open(p, encoding="utf-8-sig", newline="") as fh:
            rd = csv.DictReader(fh)
            cols = [c for c in (rd.fieldnames or []) if c]
            key = next((c for c in cols if "row" in c.lower()), (cols[0] if cols else None))
            for r in rd:
                try:
                    ex.add(int(float(r.get(key))))
                except (TypeError, ValueError):
                    continue
    except FileNotFoundError:
        return set()
    return ex


def retro():
    """Mekanisme exit di jurnal (fill-based), SIDECAR-AWARE: bar-based vs live-check (K85)."""
    fl = lambda s: float(s) if s not in (None, "") else None  # noqa: E731
    agg = C.defaultdict(list)
    try:
        rows = list(csv.DictReader(open(JOURNAL, encoding="utf-8-sig")))
    except FileNotFoundError:
        return [], 0, 0
    ex = _excluded()
    skipped = 0
    for i, r in enumerate(rows):
        if i in ex:
            skipped += 1
            continue
        if not (r.get("event_kind") or "").upper().startswith("SELL"):
            continue
        p = fl(r.get("outcome_pct"))
        if p is None:
            continue
        tag = re.sub(r"^\s*\[[^\]]*\]\s*", "", r.get("msg") or "").split("(")[0].strip()[:22]
        agg[tag].append(p)
    out = []
    for tag, v in sorted(agg.items(), key=lambda kv: sum(kv[1])):
        if len(v) < 3:
            continue
        tot = 10 * sum(v)  # usd = 1000 x pct/100
        out.append((tag, len(v), tot, tot / len(v), sum(v) / len(v),
                    100 * sum(1 for x in v if x > 0) / len(v)))
    return out, len(ex), skipped


BR_KEYS = ("cut", "sl", "trail")


def breach_of(c):
    """Breach live-check yg ADA (priority cut > sl > trail) -> (key, breach_pct, delta_pp, lat).

    Praktiknya hampir selalu 'trail' yg menembak (engine exit di bar 4 jam lebih dulu).
    Bug 2026-10-11: dulu report hanya membaca 'cut_breach_pct' -> 3/18 close yg punya
    sampel sah (trail) dibuang dan tabel counterfactual tampil KOSONG.
    """
    for k in BR_KEYS:
        bp = c.get(k + "_breach_pct")
        if bp is not None:
            return k, bp, c.get(k + "_delta_pp"), c.get(k + "_latency_min")
    return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-n", type=int, default=1)
    a = ap.parse_args(argv)
    data = load_probe()
    probes = [r for r in data if r.get("event") == "probe"]
    closes = [r for r in data if r.get("event") == "close"]
    n_sus = sum(1 for c in closes if c.get("suspect"))
    closes_ok = [c for c in closes if not c.get("suspect")]
    print(f"probe rows={len(probes)} · close rows={len(closes)} · file={PROBE}")
    if n_sus:
        print(f"⚠ {n_sus} close SUSPECT (harga exit junk / unit-mismatch) DIABAIKAN "
              f"dari statistik Δ pp — delta harga ditekan, latensi tetap dihitung")
    if not data:
        print("BELUM ADA DATA — jalankan: python tools/shadow_latency_probe.py --once (atau tunggu cron)")
        return 0
    lv = liveness(probes)
    if lv:
        # FIX 09/11: jsonl diam saat bot flat (nol posisi) -> pakai beat state.json utk
        # membedakan recorder mati (stalled) dari bot idle (recorder hidup, tak ada posisi).
        beat = recorder_beat()
        if beat and beat > lv["last_ts"]:
            beat_age = (time.time() - beat) / 60.0
            lv["stalled"] = beat_age > STALL_MIN
            lv["idle"] = (not lv["stalled"]) and lv["idle"]
            last_label = f"{dt.datetime.fromtimestamp(beat):%Y-%m-%d %H:%M} ({beat_age:.0f} mnt lalu, beat state)"
        else:
            last_label = f"{dt.datetime.fromtimestamp(lv['last_ts']):%Y-%m-%d %H:%M} ({lv['age_min']:.0f} mnt lalu)"
        print(f"LIVENESS: {lv['n_sweeps']} sweep unik ({lv['n_rows']} baris) · span {lv['span_h']:.1f} jam · "
              f"terakhir {last_label}")
        print("  sweep unik/hari: " + ", ".join(f"{d}={n}" for d, n in lv["per_day"].items()))
        print("  baris/hari (posisi x sweep): "
              + ", ".join(f"{d}={n}" for d, n in lv.get("per_day_rows", lv["per_day"]).items()))
        if lv["stalled"]:
            print("  STATUS: ⚠️ PROBE STALLED — recorder mati/terhenti  (target 288 sweep/hari, cron */5)")
        elif lv["idle"]:
            print("  STATUS: OK — recorder hidup (beat segar); jsonl diam krn bot FLAT (0 posisi terbuka) "
                  "— baris probe kembali saat ada entry  (target 288 sweep/hari, cron */5)")
        else:
            print("  STATUS: OK — recorder hidup  (target 288 sweep/hari, cron */5)")
    dev = [abs(r["dev_pp"]) for r in probes if r.get("dev_pp") is not None]
    if dev:
        med = st.median(dev)
        print(f"validasi proksi harga (mcap vs bar_c): median |dev| = {med:.2f} pp · n={len(dev)} "
              f"· p90={sorted(dev)[int(0.9 * len(dev))]:.2f} pp")
    else:
        med, print_ = None, None
    if not closes_ok:
        n_cut = sum(r.get("would_cut", 0) for r in probes)
        print(f"belum ada penutupan di window probe · sweep would_cut={n_cut} "
              f"(counterfactual terisi saat engine exit)")
    else:
        print(f"\n{'tag exit':24s} {'br':5s} {'n':>3s} {'avg fill%':>9s} {'avg breach%':>11s} "
              f"{'Δ pp':>7s} {'lat med':>8s} {'Σ$ cf':>9s}")
        g = C.defaultdict(list)
        n_nobreach = 0
        for c in closes_ok:
            b = breach_of(c)
            if b is None:
                n_nobreach += 1
                continue
            k, bp, dpp, lat = b
            g[((c.get("tag") or "?")[:24], k)].append((c["fill_pct"], bp, dpp, lat))
        if n_nobreach:
            print(f"  {n_nobreach}/{len(closes_ok)} close TANPA breach live-check "
                  f"(engine exit sebelum ambang live tembak) -> tak bisa diukur")
        for (tag, k), v in sorted(g.items(), key=lambda kv: sum(x[2] or 0 for x in kv[1])):
            if len(v) < a.min_n:
                continue
            fill = st.mean(x[0] for x in v)
            br = st.mean(x[1] for x in v)
            dl = st.mean(x[2] for x in v if x[2] is not None)
            lat = [x[3] for x in v if x[3] is not None]
            print(f"{tag:24s} {k:5s} {len(v):3d} {fill:9.1f} {br:11.1f} {dl:7.1f} "
                  f"{(st.median(lat) if lat else 0):7.0f}m {10 * (fill - br):9.0f}")
        print("\nΔ pp negatif = fill terjual LEBIH MURAH dari level live-check "
              "(= kerugian krn deteksi telat). Σ$ cf = 10 x (fill - breach).")
        rows_oos = []
        for c in closes_ok:
            b = breach_of(c)
            if b is not None and c.get("exit_ts"):
                rows_oos.append((month(c["exit_ts"]), c["fill_pct"], b[1], b[2]))
        for m in sorted({x[0] for x in rows_oos}):
            sub = [x for x in rows_oos if x[0] == m]
            dl = [x[3] for x in sub if x[3] is not None]
            print(f"  OOS {m}: n={len(sub)} Δpp={(st.mean(dl) if dl else 0.0):.1f} "
                  f"Σ$ cf={sum(10 * (x[1] - x[2]) for x in sub):.0f}")
    print("\n== RETRO (jurnal, sidecar-aware): mekanisme exit, fill-based ==")
    print(f"{'tag':24s} {'n':>4s} {'Σ$':>9s} {'avg$':>7s} {'avg%':>7s} {'win%':>5s}")
    rret, nex, nskip = retro()
    for tag, n, tot, avgu, avgp, w in rret:
        print(f"{tag:24s} {n:4d} {tot:9.0f} {avgu:7.1f} {avgp:7.1f} {w:5.0f}")
    print(f"sidecar: {nex} baris dikarantina ({nskip} SELL ber-outcome) -> TIDAK dihitung")
    if med is not None and med > 3.0:
        return 1
    if lv and lv["stalled"]:
        return 2          # recorder mati -> cron kirim alert (bukan digest normal)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
