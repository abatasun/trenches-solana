#!/usr/bin/env python3
"""Replay A/B pada PATH BAR YANG SAMA (bar 4h), split-waktu OOS. Read-only, stdlib.

Mode aturan:
  --rule trail   (P2)  : A/B trailing N% dari peak, TP cap opsional.
  --rule cutloss (P2b) : A/B cut-loss dini K45/K50 (-N% bila MFE<mfe% setelah `bars` bar)
                         di dalam envelope exit-only (trailing close-based, SL, TP, timeout).

Pair BUY->SELL LIFO per token[:16]; path dari logs/regime_state/<tok>*.json `bars_4h`.
Causal: bar ts >= ts entry; peak/MFE hanya dari bar <= i. OOS split default 2026-10-01.

REPRODUCIBILITY: `logs/regime_state/` LIVE (engine menulis tiap siklus) -> Σ replay bergerak
antar-run walau kode sama. Karena itu WAJIB freeze dulu:
  1) build+freeze :  trail_ab_replay.py --freeze logs/_replay_freeze_<label>.json
  2) A/B dari beku:  trail_ab_replay.py --in logs/_replay_freeze_<label>.json --rule trail --retr 15,20
                     trail_ab_replay.py --in <file> --rule cutloss --cut 12,0

Pakai lain: --split YYYY-MM-DD · --tp 40 (0=tanpa cap) · --cut-bars 2 · --cut-mfe 10
            --trail 15 --sl -20 · --fill level|close · --only-cut [--json]
"""
import argparse, csv, glob, json, math, os, re, sys, time
from collections import defaultdict

ROOT = "D:/bots/trenches-playbook-bot"
sys.path.insert(0, os.path.join(ROOT, "tools"))
from journal_sidecar import load_corrections, is_corrected, usd_real  # noqa: E402

fnum = lambda x: float(str(x).replace("$", "").replace(",", ".")) if x not in (None, "") else None
clean = lambda m: re.sub(r"^\s*\[[^\]]*\]\s*", "", (m or "")).strip()


def sim(bars, ep, retr, tp=None, fill="level", order="peak-first"):
    """MODE trail: TP tp (di level) lalu trailing retr dari peak.

    order:
      peak-first  (default, histori): peak diperbarui dgn high bar INI dulu, baru
                  dicek low/close bar ini → level bisa berasal dari peak bar yang
                  SAMA dgn trough → ambigu urutan intra-bar (optimistis).
      check-first : level dihitung dari peak SEBELUM bar ini (path tak ambigu),
                  peak baru diperbarui setelah pengecekan. Ini yang meniru
                  trailing stop nyata & dipakai engine sejak K-P4.
    """
    peak = ep
    for b in bars:
        h, l, c = b[2], b[3], b[4]
        if tp and h >= ep * (1 + tp):
            return tp * 100.0
        if order == "check-first":
            lvl = peak * (1 - retr)
            if (l <= lvl) if fill == "level" else (c < lvl):
                return (lvl / ep - 1) * 100.0 if fill == "level" else (c / ep - 1) * 100.0
            if h > peak:
                peak = h
            continue
        if h > peak:
            peak = h
        lvl = peak * (1 - retr)
        hit = (l <= lvl < peak) if fill == "level" else (c < lvl < peak)
        if hit:
            return (lvl / ep - 1) * 100.0 if fill == "level" else (c / ep - 1) * 100.0
    return (bars[-1][4] / ep - 1) * 100.0


def sim_cut(bars, ep, cut_pct, cut_bars, cut_mfe, trail, sl, tp, fill="level"):
    """MODE cutloss: urutan ExitOnlyStrategy.on_bar (K50) —
    update MFE -> cut-loss dini -> trailing (bar.close < peak*(1-trail)) -> SL -> TP -> timeout.
    cut_pct=0 -> cut OFF (kontrol). fill: 'level' = zero-latency, 'close' = latensi 1 bar.
    """
    peak, mfe = ep, 0.0
    for i, b in enumerate(bars, start=1):
        h, l, c = b[2], b[3], b[4]
        if h > peak:
            peak = h
        hi = (h / ep - 1) * 100.0
        if hi > mfe:
            mfe = hi
        if cut_pct and i >= cut_bars and mfe < cut_mfe:
            lvl = ep * (1 - cut_pct / 100.0)
            if l <= lvl:
                return (lvl / ep - 1) * 100.0 if fill == "level" else (c / ep - 1) * 100.0
        if trail:
            tpx = peak * (1 - trail / 100.0)
            if c < tpx:
                return (c / ep - 1) * 100.0
        if sl is not None and l <= ep * (1 + sl / 100.0):
            return sl
        if tp and h >= ep * (1 + tp / 100.0):
            return tp
    return (bars[-1][4] / ep - 1) * 100.0


def sim_ladder(bars, ep, tps, fracs, trail, sl, fill="level", order="check-first"):
    """MODE ladder (K211 30/11, Fase-2 plan operator): jual fraksi fracs[i] di
    TP tps[i] (level), sisa digantung trailing trail% dari peak, SL sl% utk
    sisa. Urutan intra-bar per bar: rung TP (high) → trail (check-first:
    level dari peak bar SEBELUMNYA) → SL. Return % total terbobot ep.
    tps kosong = envelope trail+SL murni (kontrol B — beda tunggal dgn A)."""
    peak = ep
    done, sold, rung = 0.0, 0.0, 0
    for b in bars:
        h, l, c = b[2], b[3], b[4]
        while rung < len(tps) and h >= ep * (1 + tps[rung] / 100.0):
            done += fracs[rung] * float(tps[rung])
            sold += fracs[rung]
            rung += 1
        if sold < 1.0 - 1e-9:
            lvl = peak * (1 - trail / 100.0)
            hit = (l <= lvl) if fill == "level" else (c < lvl)
            if hit:
                ret = ((lvl / ep - 1.0) * 100.0 if fill == "level"
                       else (c / ep - 1.0) * 100.0)
                return done + (1.0 - sold) * ret
            if h > peak:
                peak = h
            if sl is not None:
                slpx = ep * (1 + sl / 100.0)
                hit = (l <= slpx) if fill == "level" else (c < slpx)
                if hit:
                    ret = ((slpx / ep - 1.0) * 100.0 if fill == "level"
                           else (c / ep - 1.0) * 100.0)
                    return done + (1.0 - sold) * ret
    if sold < 1.0 - 1e-9:
        done += (1.0 - sold) * (bars[-1][4] / ep - 1.0) * 100.0
    return done


def arm(bars, ep, rule, a, b, tp, fill, order="peak-first"):
    if rule == "cutloss":
        return (sim_cut(bars, ep, a[0], a[1], a[2], a[3], a[4], tp, fill),
                sim_cut(bars, ep, b[0], b[1], b[2], b[3], b[4], tp, fill))
    if rule == "ladder":
        return (sim_ladder(bars, ep, a[0], a[1], a[2], a[3], fill),
                sim_ladder(bars, ep, b[0], b[1], b[2], b[3], fill))
    return (sim(bars, ep, a[0] / 100.0, tp, fill, order),
            sim(bars, ep, b[0] / 100.0, tp, fill, order))


def sign_test(wins, losses):
    n = wins + losses
    if n == 0:
        return 1.0
    k = max(wins, losses)
    return sum(math.comb(n, i) for i in range(k, n + 1)) / 2 ** n


def build(journal, state_glob, split_ts, only_cut):
    """Kumpulkan pasangan BUY->SELL + jendela bar (freeze-able)."""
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
        if only_cut and "cut-loss dini" not in clean(s.get("msg")):
            skip["bukan tag cut-loss"] += 1
            continue
        pth, ep = sf.get(k), fnum(b_.get("price")) or 0
        if not pth or not ep:
            skip["tanpa state/harga"] += 1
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
                        nb=len(win), tag=("cut" if "cut-loss dini" in clean(s.get("msg")) else "lain"),
                        actual=usd_real(corr, s["ts"], k, fnum(s.get("usd")) or 0.0) / 10.0,
                        ep=ep, bars=win))
    return out, dict(skip)


def load_freeze(path):
    d = json.load(open(path, encoding="utf-8-sig"))
    return d.get("pairs") or [], d.get("skip") or {}, (d.get("meta") or d)


def report(pairs, skip, la, lb, only_cut, rule, a, b, tp, fill, order="peak-first"):
    print(f"sample dipakai: {len(pairs)} | dilewati: {skip}")
    if not pairs:
        return {}
    res = [{**p, "a": arm(p["bars"], p["ep"], rule, a, b, tp, fill, order)[0],
            "b": arm(p["bars"], p["ep"], rule, a, b, tp, fill, order)[1]} for p in pairs]
    agg = {}
    def block(g, name):
        S = lambda f: sum(r[f] * 10 for r in g)
        wb = sum(1 for r in g if r["b"] > r["a"] + 0.05)
        wa = sum(1 for r in g if r["a"] > r["b"] + 0.05)
        print(f"[{name}] n={len(g)}  Σ aktual ${S('actual'):9.1f}")
        print(f"    {la}: ${S('a'):8.1f}   {lb}: ${S('b'):8.1f}   Δ(B−A) ${S('b') - S('a'):+8.1f}   "
              f"menangB={wb} menangA={wa} seri={len(g) - wb - wa}   p={sign_test(wa, wb):.3f}")
        agg[name] = dict(n=len(g), s_a=S("a"), s_b=S("b"), win_a=wa, win_b=wb, p=sign_test(wa, wb))
    for w in ("Sep", "Okt", "ALL"):
        g = [r for r in res if w == "ALL" or r["w"] == w]
        if g:
            block(g, w)
    gc = [r for r in res if r["tag"] == "cut"]
    if gc:
        block(gc, "tag=cut")
    for reg in sorted({r["regime"] for r in pairs}):
        for w in ("Sep", "Okt"):
            g = [r for r in res if r["regime"] == reg and r["w"] == w]
            if len(g) < 2:
                continue
            S = lambda f: sum(r[f] * 10 for r in g)
            wa = sum(1 for r in g if r["a"] > r["b"] + 0.05)
            wb = sum(1 for r in g if r["b"] > r["a"] + 0.05)
            print(f"{reg:12s} {w} n={len(g):3d}  A ${S('a'):8.1f}  B ${S('b'):8.1f}  "
                  f"Δ${S('b') - S('a'):+8.1f}  menangB={wb} menangA={wa} p={sign_test(wa, wb):.3f}")
    return agg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rule", choices=("trail", "cutloss", "ladder"), default="trail")
    ap.add_argument("--journal", default=os.path.join(ROOT, "logs", "regime_journal.csv"))
    ap.add_argument("--state-glob", default=os.path.join(ROOT, "logs", "regime_state", "*.json"))
    ap.add_argument("--split", default="2026-10-01")
    ap.add_argument("--retr", default="15,20", help="A,B (%% trailing) — mode trail")
    ap.add_argument("--cut", default="12,0", help="A,B (%% cut-loss; 0=OFF) — mode cutloss")
    ap.add_argument("--cut-bars", type=int, default=2)
    ap.add_argument("--cut-mfe", type=float, default=10.0)
    ap.add_argument("--trail", type=float, default=15.0)
    ap.add_argument("--sl", type=float, default=-20.0)
    ap.add_argument("--tp", type=float, default=40.0, help="0 = tanpa cap")
    ap.add_argument("--ladder-tp", default="10,18,30",
                    help="rung TP %% — mode ladder (K211)")
    ap.add_argument("--ladder-frac", default="40,30,30",
                    help="fraksi jual per rung — mode ladder (dinormalisasi)")
    ap.add_argument("--fill", choices=("level", "close"), default="level")
    ap.add_argument("--order", choices=("peak-first", "check-first"), default="peak-first",
                    help="urutan intra-bar: peak-first=histori (ambigu bar sama), "
                         "check-first=level dari peak bar SEBELUMNYA (dipakai engine K-P4)")
    ap.add_argument("--only-cut", action="store_true")
    ap.add_argument("--freeze", help="tulis snapshot pasangan+bar (WAJIB utk reproducibility)")
    ap.add_argument("--in", dest="fin", help="baca snapshot beku, jangan baca state live")
    ap.add_argument("--json", action="store_true")
    x = ap.parse_args()
    split_ts = time.mktime(time.strptime(x.split, "%Y-%m-%d"))
    tp = x.tp if x.tp else None

    if x.fin:
        pairs, skip, meta = load_freeze(x.fin)
        print(f"FREEZE {x.fin} | dibuat {meta.get('created')} | split {meta.get('split')} "
              f"| state-max-mtime {meta.get('state_mtime_max')}")
        if x.split != meta.get("split") and meta.get("split"):
            print(f"  ! split diminta {x.split} != freeze {meta.get('split')} (label w tetap dari freeze)")
    else:
        pairs, skip = build(x.journal, x.state_glob, split_ts, x.only_cut)
        if x.freeze:
            mts = [os.path.getmtime(p) for p in glob.glob(x.state_glob)]
            meta = dict(created=time.strftime("%Y-%m-%d %H:%M:%S"), split=x.split,
                        journal=x.journal, state_glob=x.state_glob,
                        state_mtime_max=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(max(mts))) if mts else None,
                        n_pairs=len(pairs))
            os.makedirs(os.path.dirname(x.freeze) or ".", exist_ok=True)
            json.dump(dict(meta=meta, skip=skip, pairs=pairs), open(x.freeze, "w", encoding="utf-8"))
            print(f"FREEZE ditulis: {x.freeze} ({len(pairs)} pasangan) {meta}")

    if x.rule == "cutloss":
        ca, cb = [float(v) for v in x.cut.split(",")]
        a = (ca, x.cut_bars, x.cut_mfe, x.trail, x.sl)
        b = (cb, x.cut_bars, x.cut_mfe, x.trail, x.sl)
        la, lb = (f"cut {ca:.0f}%" if ca else "cut OFF"), (f"cut {cb:.0f}%" if cb else "cut OFF")
    elif x.rule == "ladder":
        # [K211] ladder TP parsial A vs envelope trail+SL murni B (beda tunggal).
        # Default ladder = 10/18/30 dgn fraksi 40/30/30 (rencana Fase-2 operator).
        tps = [float(v) for v in x.ladder_tp.split(",")]
        fr = [float(v) for v in x.ladder_frac.split(",")]
        fr = [f / sum(fr) for f in fr]
        a = (tps, fr, x.trail, x.sl)
        b = ([], [], x.trail, x.sl)
        la = "ladder " + "/".join(f"{t:.0f}%" for t in tps)
        lb = f"trail {x.trail:.0f}% murni"
    else:
        a = (float(x.retr.split(",")[0]),)
        b = (float(x.retr.split(",")[1]),)
        la, lb = f"trail {a[0]:.0f}%", f"trail {b[0]:.0f}%"
    print(f"rule={x.rule} fill={x.fill} split={x.split} envelope: trail {x.trail:.0f}% SL {x.sl:.0f}% TP {x.tp:.0f}%"
          + (f" cut_bars={x.cut_bars} cut_mfe={x.cut_mfe:.0f}%" if x.rule == "cutloss"
             else (f" rung={x.ladder_tp} frac={x.ladder_frac}" if x.rule == "ladder" else "")))
    print(f"order={x.order}" + (" (cutloss: order peak-first tetap)" if x.rule == "cutloss" else ""))
    agg = report(pairs, skip, la, lb, x.only_cut, x.rule, a, b, tp, x.fill, x.order)
    if x.json:
        print(json.dumps(dict(agg=agg, skip=skip, n=len(pairs))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
