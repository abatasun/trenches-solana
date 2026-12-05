# -*- coding: utf-8 -*-
"""[K-P5 13/10] Monitor REALISASI exit: harga FILL vs harga LEVEL trigger.

Menjawab: dari perbaikan K-P3 (trail 10%) + K-P4 (exit intra-bar, fill di level),
berapa yang benar-benar terwujud di LIVE?

Sumber utama: logs/regime_exit_diag.csv (DIAG-L2 07/10)
  ev_price_raw = harga KEPUTUSAN strategi / level trigger SEBELUM K13b ditimpa
  ev_price     = harga FILL yang benar-benar dijurnal (K13b = harga live)

Level untuk baris K85 (ev_src=k85_live) tak lewat K13b -> level dari msg intra-bar:
  'K85 real-time trailing: $F < peak $P - T%' -> level = P*(1-T/100)
  'K85 real-time SL: live $F <= SL $L'        -> level = kolom sl_px (fallback)
  'trailing T% dari peak (exit-only)'         -> level = ev_price_raw
  'TP (exit-only)' / 'cut-loss dini T%'       -> level = ev_price_raw

Metrik (tanda seragam semua aturan):
  drift%   = (fill/level - 1)*100    negatif = fill LEBIH BURUK dari level
  cost_usd = |usd| * (1 - fill/level) positif = arus kas HILANG vs fill di level
                                      (negatif = windfall, fill kebetulan lebih baik)

Guard sanity: rasio fill/level >2x atau <0,5x = artefak harga (kelas K13 `$1`,
K92b live-px junk) -> ditandai SUSPECT, DIKELUARKAN dari agregat, dihitung terpisah.

Sifat: ADITIF MURNI, read-only. Tanpa argumen = seluruh file. --quiet = diam bila n=0.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import statistics as st
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WIB = timezone(timedelta(hours=7))
DIAG_DEF = ROOT / "logs" / "regime_exit_diag.csv"
JOURNAL_DEF = ROOT / "logs" / "regime_journal.csv"
STATE_DEF = ROOT / "logs" / "kp4_realisasi_state.json"

RE_K85_TRAIL = re.compile(r"peak \$([0-9eE.+-]+)\s*-\s*([0-9.]+)%")
RE_K85_SL = re.compile(r"SL \$([0-9eE.+-]+)")
SUSPECT_HI, SUSPECT_LO = 2.0, 0.5


def _f(x):
    try:
        if x is None or x == "":
            return None
        return float(x)
    except Exception:
        return None


def classify(msg: str) -> str:
    low = (msg or "").strip().lower()
    if low.startswith("k85 real-time trailing"):
        return "K85_TRAIL"
    if low.startswith("k85 real-time sl"):
        return "K85_SL"
    if low.startswith("trailing"):
        return "BAR_TRAIL"
    if low.startswith("tp"):
        return "BAR_TP"
    if "cut-loss" in low:
        return "BAR_K50"
    if low.split("(")[0].strip().endswith("sl"):
        return "BAR_SL"
    return "OTHER"


def level_of(row: dict):
    """Level trigger (harga) untuk satu baris diagnosa. None bila tak bisa diturunkan."""
    rule, msg = row.get("rule"), (row.get("msg") or "")
    if rule == "K85_TRAIL":
        mo = RE_K85_TRAIL.search(msg)
        if mo:
            peak, pct = _f(mo.group(1)), _f(mo.group(2))
            if peak and pct is not None:
                return peak * (1.0 - pct / 100.0)
        return None
    if rule == "K85_SL":
        mo = RE_K85_SL.search(msg)
        if mo:
            return _f(mo.group(1))
        return _f(row.get("sl_px"))
    return _f(row.get("ev_price_raw"))


def parse_ts_wib(s: str):
    try:
        return datetime.strptime((s or "").strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=WIB)
    except Exception:
        return None


def _trail_label(msg: str) -> str:
    """Label persen trail ('10%','15%','20%') — cek deployment K-P3."""
    m = re.search(r"trailing[:\s]+(\d+(?:\.\d+)?)%", msg or "", re.I)
    if m:
        return m.group(1) + "%"
    m2 = re.search(r"peak\s+\$?[0-9eE.+-]+\s*-\s*(\d+(?:\.\d+)?)%", msg or "", re.I)
    return m2.group(1) + "%" if m2 else ""


def load_diag(path: Path, since=None):
    out = []
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if (r.get("kind") or "") != "EXIT":
                continue
            ts = parse_ts_wib(r.get("ts_wib"))
            if ts is None or (since is not None and ts <= since):
                continue
            r["rule"] = classify(r.get("msg") or "")
            lvl, fill = level_of(r), _f(r.get("ev_price"))
            usd = _f(r.get("ev_usd"))
            if usd is None:
                usd = _f(r.get("usd"))
            drift_pct = cost_usd = None
            suspect = False
            if lvl and fill and lvl > 0:
                ratio = fill / lvl
                suspect = ratio > SUSPECT_HI or ratio < SUSPECT_LO
                drift_pct = round((ratio - 1.0) * 100.0, 4)
                if usd is not None:
                    cost_usd = round(abs(usd) * (1.0 - ratio), 2)
            out.append({
                "ts": ts, "ts_s": ts.strftime("%Y-%m-%d %H:%M:%S"),
                "day": ts.strftime("%Y-%m-%d"), "hour_wib": ts.hour,
                "lane": (r.get("regime") or "").strip() or "?",
                "sym": (r.get("sym") or "").strip(), "token16": r.get("token16") or "",
                "rule": r["rule"], "src": (r.get("ev_src") or "").strip(),
                "level": lvl, "raw": _f(r.get("ev_price_raw")), "fill": fill,
                "live": _f(r.get("live_px")), "usd": usd, "pct": _f(r.get("ev_pct")),
                "drift_pct": drift_pct, "cost_usd": cost_usd, "suspect": suspect,
                "flag": (r.get("flag") or ""), "trail_lbl": _trail_label(r.get("msg") or ""),
                "msg": (r.get("msg") or "")[:80],
            })
    return out


def _money(v):
    if v is None:
        return "-"
    a = abs(v)
    if a >= 1e6:
        return f"{v/1e6:+.2f}M$"
    if a >= 1e3:
        return f"{v/1e3:+.2f}k$"
    return f"{v:+.2f}$"


def _pct(v):
    return "  -" if v is None else f"{v:+7.2f}%"


def _q(vals, q):
    if not vals:
        return None
    if len(vals) == 1:
        return vals[0]
    i = q * (len(vals) - 1)
    lo, hi = int(i), min(int(i) + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (i - lo)


def agg(rows) -> dict:
    ok = [r for r in rows if not r["suspect"]]
    d = sorted(v for v in (r["drift_pct"] for r in ok) if v is not None)
    c = [r["cost_usd"] for r in ok if r.get("cost_usd") is not None]
    n_usd = len([r for r in ok if r.get("usd") is not None])
    return {
        "n": len(rows), "n_ok": len(ok), "n_suspect": len(rows) - len(ok),
        "n_drift": len(d), "n_usd": n_usd,
        "med": round(st.median(d), 2) if d else None,
        "mean": round(sum(d) / len(d), 2) if d else None,
        "p25": round(_q(d, 0.25), 2) if d else None,
        "p75": round(_q(d, 0.75), 2) if d else None,
        "min": round(d[0], 2) if d else None,
        "max": round(d[-1], 2) if d else None,
        "n_worse": sum(1 for v in d if v < -0.005),
        "n_better": sum(1 for v in d if v > 0.005),
        "sum_cost": round(sum(c), 2) if c else None,
    }


def _row_line(label, a, w=24):
    if not a["n"]:
        return f"  {label:<{w}} n=0"
    sus = f" (+{a['n_suspect']} suspect)" if a["n_suspect"] else ""
    return (f"  {label:<{w}} n={a['n_ok']:>3}{sus:<13} med={_pct(a['med'])} "
            f"p25={_pct(a['p25'])} p75={_pct(a['p75'])} "
            f"rentang=[{_pct(a['min'])},{_pct(a['max'])}] "
            f"buruk={a['n_worse']:>3} baik={a['n_better']:>3} cost={_money(a['sum_cost'])}")


def build_report(rows, since=None, until=None, warn_n=20) -> str:
    L = ["== REALISASI EXIT LIVE: harga FILL vs LEVEL trigger (K-P3 trail 10% / K-P4 fill-level) =="]
    win = (f"{since.strftime('%Y-%m-%d %H:%M') if since else 'awal'} s/d "
           f"{until.strftime('%Y-%m-%d %H:%M') if until else 'kini'} WIB")
    L.append(f"jendela: {win} | exit tercatat: {len(rows)}")
    a = agg(rows)
    L.append("")
    L.append(_row_line("SEMUA EXIT", a))
    L.append("  (buruk/baik = fill di bawah/atas level >0,005%; cost = arus kas hilang krn fill != level)")
    L.append("")
    L.append("-- per aturan exit (drift negatif = fill lebih buruk dari level) --")
    for rule in ("BAR_TRAIL", "K85_TRAIL", "BAR_TP", "BAR_K50", "K85_SL", "BAR_SL", "OTHER"):
        sub = [r for r in rows if r["rule"] == rule]
        if sub:
            L.append(_row_line(rule, agg(sub)))
    L.append("")
    L.append("-- per lane --")
    for lane in sorted({r["lane"] for r in rows}):
        L.append(_row_line(lane, agg([r for r in rows if r["lane"] == lane])))
    L.append("")
    L.append("-- per hari (WIB) --")
    for day in sorted({r["day"] for r in rows}):
        L.append(_row_line(day, agg([r for r in rows if r["day"] == day])))
    L.append("")
    L.append("-- deployment & sumber --")
    tl, src, su = {}, {}, []
    for r in rows:
        if r["rule"] in ("BAR_TRAIL", "K85_TRAIL"):
            tl[r["trail_lbl"] or "?"] = tl.get(r["trail_lbl"] or "?", 0) + 1
        src[r["src"] or "?"] = src.get(r["src"] or "?", 0) + 1
        if r["suspect"]:
            su.append(r)
    L.append("  label trail: " + (", ".join(f"{k}={v}" for k, v in sorted(tl.items())) or "-")
             + "   (10% = K-P3 aktif; 15/20% = baris SEBELUM deploy)")
    L.append("  sumber trigger: " + ", ".join(f"{k}={v}" for k, v in sorted(src.items())))
    if su:
        L.append(f"  SUSPECT dikeluarkan dari agregat: {len(su)} baris")
        for r in su[:4]:
            L.append(f"    {r['ts_s']} {r['lane']:<12} {r['sym'][:12]:<12} fill={r['fill']} "
                     f"level={r['level']} rasio={r['fill']/r['level']:.1f}x")
    L.append("")
    L.append(f"-- VERDICT -- (n_drift={a['n_drift']} dari {a['n']} exit, {a['n_usd']} punya nilai $)")
    if a["n_drift"] < warn_n:
        L.append(f"  SAMPEL KECIL (n<{warn_n}) -> BELUM bisa disimpulkan. Jangan ambil keputusan dari ini.")
    elif a["med"] is not None and a["med"] < -0.5:
        L.append(f"  FILL LEBIH BURUK dari level: med {a['med']:+.2f}%, arus kas hilang {_money(a['sum_cost'])}")
        L.append("  -> realisasi K-P4 < delta teoritis; penyebab utama = jeda poll (K85) & gap pasar.")
    elif a["med"] is not None and a["med"] > 0.5:
        L.append(f"  FILL LEBIH BAIK dari level: med {a['med']:+.2f}%, selisih {_money(a['sum_cost'])}")
        L.append("  -> perbaikan K-P3/K-P4 terwujud di live.")
    else:
        L.append(f"  FILL SETARA level: med {a['med']:+.2f}%, selisih {_money(a['sum_cost'])}")
        L.append("  -> K-P4 (fill di level) terverifikasi; sisa selisih = jeda poll/gap pasar.")
    L.append("  CATATAN: level K85 dari msg intra-bar; level bar dari ev_price_raw (DIAG-L2).")
    L.append("  CATATAN: di jalur K85 trigger = harga live menembus level, jadi drift<=0 by design;")
    L.append("           besarnya = jeda poll (<=180s). Di jalur bar, fill dari K13b (harga live) -> bisa 2 arah.")
    L.append("  cost_usd=|usd|*(1-fill/level); nol-latensi TIDAK diasumsikan. Read-only.")
    return "\n".join(L)


def journal_fill_check(rows, journal_path: Path, tol_s: float = 900.0) -> str:
    """Integritas: harga fill di DIAG benar-benar yang tercatat di jurnal (K13b)."""
    if not journal_path or not journal_path.exists():
        return "  jurnal: (tidak dibaca)"
    want = [r for r in rows if r.get("fill")]
    if not want:
        return "  jurnal: tak ada baris untuk dicek"
    idx = {}
    with open(journal_path, "r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if (r.get("event_kind") or "") != "SELL":
                continue
            p = _f(r.get("price"))
            try:
                t = float(r.get("ts") or 0)
            except Exception:
                continue
            if p:
                idx.setdefault((r.get("token") or "")[:16], []).append((t, p))
    hit = miss = 0
    for r in want:
        cand = idx.get(r["token16"], [])
        if not cand:
            continue
        te = r["ts"].timestamp()
        t, p = min(cand, key=lambda x: abs(x[0] - te))
        if abs(t - te) <= tol_s and abs(p / r["fill"] - 1.0) < 1e-3:
            hit += 1
        else:
            miss += 1
    if not hit + miss:
        return "  jurnal: tak ada SELL cocok (token/ts)"
    return (f"  jurnal: harga fill cocok {hit}/{hit+miss} SELL di jurnal (±15 menit, tol 0,1%)"
            + ("" if not miss else f"; {miss} beda -> periksa"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Monitor realisasi exit (fill vs level trigger)")
    ap.add_argument("--diag", default=str(DIAG_DEF))
    ap.add_argument("--journal", default=str(JOURNAL_DEF))
    ap.add_argument("--since", default=None, help="'YYYY-MM-DD HH:MM:SS' WIB atau epoch")
    ap.add_argument("--until", default=None)
    ap.add_argument("--hours", type=float, default=None, help="jendela N jam terakhir")
    ap.add_argument("--state", default=None, help="file state (mode cron: since = run terakhir)")
    ap.add_argument("--write-state", action="store_true")
    ap.add_argument("--json", default=None)
    ap.add_argument("--quiet", action="store_true", help="diam bila n=0 (mode cron)")
    ap.add_argument("--min-n", type=int, default=1, dest="min_n",
                    help="diam bila baris baru < N (mode cron: kumpulkan batch dulu; state TIDAK ditulis)")
    ap.add_argument("--no-journal", action="store_true")
    a = ap.parse_args(argv)

    now = datetime.now(WIB)
    since = parse_ts_wib(a.since) if a.since and ":" in (a.since or "") else None
    if a.since and since is None:
        try:
            since = datetime.fromtimestamp(float(a.since), WIB)
        except Exception:
            since = None
    if a.hours:
        since = now - timedelta(hours=a.hours)
    state_p = Path(a.state) if a.state else None
    if state_p and state_p.exists():
        try:
            _s = json.loads(state_p.read_text(encoding="utf-8")).get("last_ts")
            if _s:
                since = datetime.fromtimestamp(float(_s), WIB)
        except Exception:
            pass
    until = parse_ts_wib(a.until) if a.until else None

    dp = Path(a.diag)
    if not dp.exists():
        if not a.quiet:
            print(f"[kp4] diag tidak ada: {dp}")
        return 0
    rows = load_diag(dp, since=since)
    if until:
        rows = [r for r in rows if r["ts"] <= until]
    if not rows:
        if not a.quiet:
            print(f"[kp4] tak ada baris EXIT di jendela {since} s/d {until} (file: {dp.name})")
        return 0
    if len(rows) < a.min_n:
        # batch belum cukup -> DIAM dan JANGAN tulis state, supaya baris ini ikut run berikutnya
        if not a.quiet:
            print(f"[kp4] {len(rows)} baris baru < --min-n {a.min_n} -> ditahan (state tidak ditulis)")
        return 0

    print(build_report(rows, since=since, until=until))
    if not a.no_journal:
        print(journal_fill_check(rows, Path(a.journal)))
    if a.json:
        Path(a.json).write_text(json.dumps({
            "generated_wib": now.strftime("%Y-%m-%d %H:%M:%S"),
            "since": since.strftime("%Y-%m-%d %H:%M:%S") if since else None,
            "until": until.strftime("%Y-%m-%d %H:%M:%S") if until else None,
            "n_rows": len(rows), "all": agg(rows),
            "by_rule": {k: agg([r for r in rows if r["rule"] == k]) for k in sorted({r["rule"] for r in rows})},
            "by_lane": {k: agg([r for r in rows if r["lane"] == k]) for k in sorted({r["lane"] for r in rows})},
        }, indent=2), encoding="utf-8")
    if a.write_state and state_p:
        state_p.parent.mkdir(parents=True, exist_ok=True)
        state_p.write_text(json.dumps({"last_ts": now.timestamp(),
                                       "written_wib": now.strftime("%Y-%m-%d %H:%M:%S")}),
                           encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
