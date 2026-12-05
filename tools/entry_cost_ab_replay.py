#!/usr/bin/env python3
"""A/B replay pada PATH BAR YANG SAMA (bar 4h), split-waktu OOS. Read-only, stdlib.

Dua keputusan yang diuji (dipakai bersama `tools/trail_ab_replay.py`):

  --rule filter      : gate biaya entry (K33). Ambiguitas yang dibereskan:
                       K33 membatasi est_impact = usd/(2*liq) <= 5%  ==>  ec = 0.3 + usd/liq*100
                       boleh sampai ~10.3%. Di sini sweep ambang ec (%) dan pilih di
                       IN-SAMPLE (Sep), konfirmasi di OOS (Okt). Arm KEEP (ec<=T) vs DROP (ec>T).

  --rule partial-tp  : scale-out sebagian di level +X% lalu SISA ikut envelope
                       (K50 cut -> trail(close) -> SL -> TP -> timeout). A = exit tunggal
                       (perilaku sekarang), B = partial. Kedua arm pada path yang SAMA.

Envelope disalin dari `base.ExitOnlyStrategy.on_bar` (urutan & isi sama; fill level).
Param default = config live: trail 15% · SL -20% · TP +40% · K50 cut 12% (2 bar, MFE<10%).

REPRODUCIBILITY: `logs/regime_state/` LIVE (engine menulis tiap siklus) -> Σ bergerak
antar-run walau kode sama. Karena itu WAJIB freeze dulu:
  1) build+freeze :  entry_cost_ab_replay.py --freeze logs/_replay_freeze_<label>.json
  2) dari beku    :  entry_cost_ab_replay.py --in <file> --rule filter --sweep 1.5,2,2.5,3,5
                     entry_cost_ab_replay.py --in <file> --rule partial-tp --pt 20 --frac 50

Contoh lain: --split 2026-10-01 · --tp 40 (0=tanpa cap) --cut 12 --cut-bars 2 --cut-mfe 10
             --trail 15 --sl -20 --fill level|close --json
"""
import argparse
import csv
import glob
import json
import math
import os
import re
import sys
import time
from collections import defaultdict

ROOT = "D:/bots/trenches-playbook-bot"
sys.path.insert(0, os.path.join(ROOT, "tools"))
from journal_sidecar import is_corrected, load_corrections, usd_real  # noqa: E402

fnum = lambda x: float(str(x).replace("$", "").replace(",", ".")) if x not in (None, "") else None
clean = lambda m: re.sub(r"^\s*\[[^\]]*\]\s*", "", (m or "")).strip()


# ---------------------------------------------------------------- simulasi exit
def sim_exit(bars, ep, trail=15.0, sl=-20.0, tp=40.0, cut_pct=12.0, cut_bars=2,
             cut_mfe=10.0, max_bars=None, pt=None, frac=0.5, fill="level"):
    """Replay envelope exit pada path bar. Kembalikan outcome % (berbobot bila partial).

    Urutan per bar (mengikuti base.ExitOnlyStrategy.on_bar):
      partial-TP (bila pt) -> K50 cut -> trail(close) -> SL -> TP -> timeout.
    Catatan: partial dievaluasi lebih dulu di bar yang sama supaya keputusan
    scale-out tidak "ditelan" trailing/TP pada bar yang sama.
    """
    peak, mfe, cut_done = ep, 0.0, False
    rem, realized, pt_done = 1.0, 0.0, False
    for i, b in enumerate(bars, start=1):
        h, l, c = b[2], b[3], b[4]
        if h > peak:
            peak = h
        hi = (h / ep - 1) * 100.0
        if hi > mfe:
            mfe = hi
        if pt is not None and not pt_done:
            lvl = ep * (1 + pt / 100.0)
            if h >= lvl:
                pt_done = True
                s = min(frac, rem)
                realized += s * pt
                rem -= s
                if rem <= 1e-9:
                    return realized
        if (not cut_done) and cut_pct and i >= cut_bars and mfe < cut_mfe:
            cl = ep * (1 - cut_pct / 100.0)
            if l <= cl:
                cut_done = True
                ret = (cl / ep - 1) * 100.0 if fill == "level" else (c / ep - 1) * 100.0
                return realized + rem * ret
        if trail is not None:
            tpx = peak * (1 - trail / 100.0)
            if c < tpx:
                return realized + rem * ((c / ep - 1) * 100.0)
        if sl is not None and l <= ep * (1 + sl / 100.0):
            return realized + rem * sl
        if tp and h >= ep * (1 + tp / 100.0):
            return realized + rem * tp
        if max_bars and i >= max_bars:
            return realized + rem * ((c / ep - 1) * 100.0)
    return realized + rem * ((bars[-1][4] / ep - 1) * 100.0)


# ---------------------------------------------------------------- statistik
def block(g, key):
    """Ringkas satu arm/grup: n, Σ$, WR, PF (per posisi $1000)."""
    usd = [r[key] * 10.0 for r in g]
    w = [u for u in usd if u > 0]
    lo = [u for u in usd if u <= 0]
    sw, sl_ = sum(w), -sum(lo)
    return dict(n=len(g), s=sum(usd), wr=(len(w) / len(g) * 100.0) if g else 0.0,
                pf=(sw / sl_) if sl_ > 0 else (float("inf") if sw > 0 else 0.0),
                avg=(sum(usd) / len(g)) if g else 0.0)


def sign_test(wins, losses):
    n = wins + losses
    if n == 0:
        return 1.0
    k = max(wins, losses)
    return sum(math.comb(n, i) for i in range(k, n + 1)) / 2 ** n


# ---------------------------------------------------------------- build/freeze
def build(journal, state_glob, split_ts):
    """Pasangan BUY->SELL LIFO per token[:16] + jendela bar (freeze-able). ec dari baris SELL."""
    corr = load_corrections()
    rows = list(csv.DictReader(open(journal, encoding="utf-8-sig")))
    stack, pairs = defaultdict(list), []
    for r in rows:
        k = (r.get("token") or "")[:16].lower()
        if r.get("event_kind") == "BUY":
            stack[k].append(r)
        elif r.get("event_kind") == "SELL":
            pairs.append((stack[k].pop() if stack[k] else None, r))
    sf = {os.path.basename(p)[:16].lower(): p for p in glob.glob(state_glob)}
    out, skip = [], defaultdict(int)
    for b_, s in pairs:
        if not b_:
            skip["tanpa BUY"] += 1
            continue
        k = s["token"][:16].lower()
        if is_corrected(corr, s["ts"], k):
            skip["dikoreksi sidecar"] += 1
            continue
        pth, ep = sf.get(k), fnum(b_.get("price")) or 0
        if not pth or not ep:
            skip["tanpa state/harga"] += 1
            continue
        ec = fnum(s.get("entry_cost_pct"))
        if ec is None:
            ec = fnum(b_.get("entry_cost_pct"))
        if ec is None:
            skip["tanpa entry_cost"] += 1
            continue
        try:
            bars = json.load(open(pth, encoding="utf-8-sig")).get("bars_4h") or []
        except Exception:
            skip["state rusak"] += 1
            continue
        bt, st = int(b_["ts"]), int(s["ts"])
        win = [list(x) for x in bars if bt <= x[0] <= st + 14400]
        if not win or not (0.5 < win[0][4] / ep < 2.0):
            skip["bar tak layak"] += 1
            continue
        out.append(dict(w="Sep" if st < split_ts else "Okt", regime=s.get("regime"), token=k,
                        nb=len(win), ec=round(ec, 3),
                        tag=("cut" if "cut-loss dini" in clean(s.get("msg")) else "lain"),
                        held=int(s["ts"]) - bt,
                        actual=usd_real(corr, s["ts"], k, fnum(s.get("usd")) or 0.0) / 10.0,
                        ep=ep, bars=win))
    return out, dict(skip)


def load_freeze(path):
    d = json.load(open(path, encoding="utf-8-sig"))
    return d.get("pairs") or [], d.get("skip") or {}, (d.get("meta") or d)


# ---------------------------------------------------------------- rule: filter
def rule_filter(pairs, sweep, split_label="Okt"):
    print(f"sample dipakai: {len(pairs)}")
    base = block(pairs, "actual")
    print(f"BASELINE (semua) n={base['n']} Σ${base['s']:.0f} WR {base['wr']:.1f}% PF {base['pf']:.2f}")
    rows = []
    for t in sweep:
        keep = [p for p in pairs if p["ec"] <= t]
        drop = [p for p in pairs if p["ec"] > t]
        ks = [p for p in keep if p["w"] == "Sep"]
        os_ = [p for p in keep if p["w"] == split_label]
        ak = block(ks, "actual")
        ao = block(os_, "actual")
        ad = block(drop, "actual")
        rows.append(dict(t=t, sep=ak, okt=ao, drop=ad, keep=keep))
        print(f"T={t:4.1f}%  Sep: keep n={ak['n']:3d} Σ${ak['s']:9.0f} WR {ak['wr']:4.1f}% PF {ak['pf']:5.2f}"
              f"  |  {split_label}: keep n={ao['n']:3d} Σ${ao['s']:9.0f} WR {ao['wr']:4.1f}% PF {ao['pf']:5.2f}"
              f"  |  drop: n={ad['n']:3d} Σ${ad['s']:9.0f}")
    if rows:
        best = max(rows, key=lambda r: r["sep"]["s"])
        print(f"\n> pilih di in-sample (Sep): T={best['t']:.1f}% -> Sep Σ${best['sep']['s']:.0f}"
              f" | OOS {split_label} Σ${best['okt']['s']:.0f} (n={best['okt']['n']}, WR {best['okt']['wr']:.1f}%,"
              f" PF {best['okt']['pf']:.2f}) vs baseline {split_label} "
              f"Σ${block([p for p in pairs if p['w'] == split_label], 'actual')['s']:.0f}")
        for w in ("Sep", "Okt", "ALL"):
            g = [p for p in best["keep"] if w == "ALL" or p["w"] == w]
            if not g:
                continue
            gb = [p for p in pairs if w == "ALL" or p["w"] == w]
            b1, b0 = block(g, "actual"), block(gb, "actual")
            print(f"    {w:3s} n={b1['n']:3d}/{b0['n']:3d}  Σ${b1['s']:9.0f} vs ${b0['s']:9.0f} "
                  f"(Δ${b1['s'] - b0['s']:+8.0f})  WR {b1['wr']:.1f}% vs {b0['wr']:.1f}%  PF {b1['pf']:.2f} vs {b0['pf']:.2f}")
    # bucket monotonicity (bukti dosis-respons)
    print("\nbucket ec (semua periode):")
    edges = [(0, 1.0), (1.0, 1.5), (1.5, 2.5), (2.5, 4.0), (4.0, 1e9)]
    for a, b in edges:
        g = [p for p in pairs if a <= p["ec"] < b]
        if g:
            bb = block(g, "actual")
            print(f"  ec {a:4.1f}-{b if b < 1e8 else 99:4.1f}%  n={bb['n']:3d}  Σ${bb['s']:9.0f}  "
                  f"rata ${bb['avg']:7.1f}  WR {bb['wr']:4.1f}%  PF {bb['pf']:5.2f}")
    return rows


# ---------------------------------------------------------------- rule: partial
def rule_partial(pairs, env, pt, frac, fill, split_label="Okt"):
    res = []
    for p in pairs:
        a = sim_exit(p["bars"], p["ep"], pt=None, fill=fill, **env)
        b = sim_exit(p["bars"], p["ep"], pt=pt, frac=frac, fill=fill, **env)
        res.append({**p, "a": a, "b": b, "act": p["actual"] * 10.0})
    print(f"sample dipakai: {len(res)}  | partial: jual {frac * 100:.0f}% di +{pt:.0f}% "
          f"(sisa ikut envelope trail {env['trail']:.0f}% SL {env['sl']:.0f}% TP {env['tp']:.0f}%)")
    agg = {}
    for w in ("Sep", "Okt", "ALL"):
        g = [r for r in res if w == "ALL" or r["w"] == w]
        if not g:
            continue
        sa, sb, sact = sum(r["a"] * 10 for r in g), sum(r["b"] * 10 for r in g), sum(r["act"] for r in g)
        wb = sum(1 for r in g if r["b"] > r["a"] + 0.05)
        wa = sum(1 for r in g if r["a"] > r["b"] + 0.05)
        ba, bb = block(g, "a"), block(g, "b")
        print(f"[{w:3s}] n={len(g):3d} Σ aktual ${sact:9.0f} | A(tunggal) ${sa:9.0f} (WR {ba['wr']:4.1f}% PF {ba['pf']:5.2f}) "
              f"| B(partial) ${sb:9.0f} (WR {bb['wr']:4.1f}% PF {bb['pf']:5.2f}) | Δ(B−A) ${sb - sa:+8.0f} "
              f"| menangB={wb} menangA={wa} seri={len(g) - wb - wa} p={sign_test(wa, wb):.3f}")
        agg[w] = dict(n=len(g), s_a=sa, s_b=sb, act=sact, p=sign_test(wa, wb))
    for reg in sorted({r["regime"] for r in res}):
        for w in ("Sep", split_label):
            g = [r for r in res if r["regime"] == reg and r["w"] == w]
            if len(g) < 3:
                continue
            sa, sb = sum(r["a"] * 10 for r in g), sum(r["b"] * 10 for r in g)
            wb = sum(1 for r in g if r["b"] > r["a"] + 0.05)
            wa = sum(1 for r in g if r["a"] > r["b"] + 0.05)
            print(f"  {reg:12s} {w} n={len(g):3d}  A ${sa:8.0f}  B ${sb:8.0f}  Δ${sb - sa:+8.0f}  "
                  f"menangB={wb} menangA={wa} p={sign_test(wa, wb):.3f}")
    return agg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rule", choices=("filter", "partial-tp"), default="filter")
    ap.add_argument("--journal", default=os.path.join(ROOT, "logs", "regime_journal.csv"))
    ap.add_argument("--state-glob", default=os.path.join(ROOT, "logs", "regime_state", "*.json"))
    ap.add_argument("--split", default="2026-10-01")
    ap.add_argument("--sweep", default="1.0,1.5,2.0,2.5,3.0,4.0,5.0")
    ap.add_argument("--pt", type=float, default=20.0, help="level scale-out (%%) — partial-tp")
    ap.add_argument("--frac", type=float, default=50.0, help="%% posisi dijual di level")
    ap.add_argument("--trail", type=float, default=15.0)
    ap.add_argument("--sl", type=float, default=-20.0)
    ap.add_argument("--tp", type=float, default=40.0, help="0 = tanpa cap")
    ap.add_argument("--cut", type=float, default=12.0, help="K50 exit (%%); 0 = OFF")
    ap.add_argument("--cut-bars", type=int, default=2)
    ap.add_argument("--cut-mfe", type=float, default=10.0)
    ap.add_argument("--max-bars", type=int, default=0, help="0 = tanpa timeout")
    ap.add_argument("--fill", choices=("level", "close"), default="level")
    ap.add_argument("--freeze")
    ap.add_argument("--in", dest="fin")
    ap.add_argument("--json", action="store_true")
    x = ap.parse_args()
    split_ts = time.mktime(time.strptime(x.split, "%Y-%m-%d"))

    if x.fin:
        pairs, skip, meta = load_freeze(x.fin)
        print(f"FREEZE {x.fin} | dibuat {meta.get('created')} | split {meta.get('split')} "
              f"| n={meta.get('n_pairs')} | state-max-mtime {meta.get('state_mtime_max')}")
    else:
        pairs, skip = build(x.journal, x.state_glob, split_ts)
        if x.freeze:
            mts = [os.path.getmtime(p) for p in glob.glob(x.state_glob)]
            meta = dict(created=time.strftime("%Y-%m-%d %H:%M:%S"), split=x.split,
                        journal=x.journal, state_glob=x.state_glob,
                        state_mtime_max=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(max(mts))) if mts else None,
                        n_pairs=len(pairs))
            os.makedirs(os.path.dirname(x.freeze) or ".", exist_ok=True)
            json.dump(dict(meta=meta, skip=skip, pairs=pairs), open(x.freeze, "w", encoding="utf-8"))
            print(f"FREEZE ditulis: {x.freeze} ({len(pairs)} pasangan) {meta}")
    print(f"dilewati: {skip}")

    env = dict(trail=x.trail, sl=x.sl, tp=(x.tp if x.tp else None), cut_pct=x.cut,
               cut_bars=x.cut_bars, cut_mfe=x.cut_mfe, max_bars=(x.max_bars or None))
    if x.rule == "filter":
        sw = [float(v) for v in x.sweep.split(",")]
        rule_filter(pairs, sw)
    else:
        print(f"rule=partial-tp fill={x.fill} split={x.split} envelope: trail {x.trail:.0f}% "
              f"SL {x.sl:.0f}% TP {x.tp:.0f}% cut {x.cut:.0f}% ({x.cut_bars} bar MFE<{x.cut_mfe:.0f}%)")
        rule_partial(pairs, env, x.pt, x.frac / 100.0, x.fill)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
