# -*- coding: utf-8 -*-
"""tools/ind_exit_oos.py — K183 (16/11): analyzer OOS kandidat exit flow-flip.

Sumber ide: tweet @magersih (16/11) poin 2 & 4 — "exit pakai volume/flow, bukan
price": netbuy flip jadi net-sell 2-3 periode berturut + ukuran sell membesar =
distribusi mulai → exit ke bid yang masih ada SEBELUM harga break.

Data: logs/regime_shadow_ind_exit.jsonl (K143, snapshot per bar posisi open:
rsi14/pc1/pc3/vol_ratio + bs_m5/m15/h1 DexScreener) di-join dgn SELL nyata
logs/regime_journal.csv (pola tools/shadow_exit_report.py 13/10).

Kandidat aturan (semua DARI DATA yang sudah ada — nol API baru):
  FF1 flow-flip     : bs_m15 < 1 DAN bs_h1 < 1 (net-sell 2 periode berturut)
  FF2 vol-collapse  : vol_ratio < 0.5 (akselerasi volume ambruk — tweet poin 2)
  FF3 signal-flip   : rsi14 < 45 DAN pc1 < 0 DAN bs_m15 < 1 (K143 asli)
  FF4 flow+vol      : FF1 DAN vol_ratio < 0.8 (flow flip + volume menyusut)

Counterfactual: trigger pada ts T → "would-exit" di live_px baris trigger
(harga yang SUDAH tercatat saat keputusan — no look-ahead: indikator di baris
ts T dibentuk dari bar 4h yang sudah close + DS rolling yang sudah lewat).
Dibandingkan dgn outcome SELL nyata pertama sesudah T (window 7 hari).

saved_usd = capital * (would_pct - actual_pct) / 100 → POSITIF = kandidat lebih baik.

Aturan bukti (doctrine): WAJIB OOS split-waktu (potong di tengah ts matched);
n per sisi >= 10 baru boleh disimpulkan; tanda selisih harus sama TRAIN & OOS.
Baca-saja: tidak mengubah state/jurnal/keputusan apa pun.

Pakai: python tools/ind_exit_oos.py
"""
import csv
import json
import os
import statistics as stx
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SHADOW = os.path.join(ROOT, "logs", "regime_shadow_ind_exit.jsonl")
JOURNAL = os.path.join(ROOT, "logs", "regime_journal.csv")
CAPITAL = 1000.0
MATCH_MAX_S = 7 * 24 * 3600.0

RULES = ("FF1", "FF2", "FF3", "FF4")


def _f(x):
    try:
        v = float(x)
        return v if v == v else None
    except Exception:
        return None


def rule_of(row: dict) -> str | None:
    """Vonis kandidat utk 1 baris snapshot. None = tidak trigger.
    bs None (DS gagal/0-sell) = data tidak cukup → bukan trigger (fail-open).
    [K185a 16/11] DS tak punya window m15 → aturan flip membaca bs_m5
    (tercepat) + bs_h1; semantik "net-sell 2 periode" = m5<1 DAN h1<1.
    [K185b 16/11] fallback USD-weighted dari cache GT (vr_usd_*) — lebih jujur
    dari tx-count (kasus VOLT K155); dipakai bila bs_* tak tersedia."""
    bs_m5, bs_h1 = _f(row.get("bs_m5")), _f(row.get("bs_h1"))
    vr = _f(row.get("vol_ratio"))
    rsi, pc1 = _f(row.get("rsi14")), _f(row.get("pc1_pct"))
    # normalisasi flip: bs_ (tx-count) diprioritaskan; fallback vr_usd_ (GT cache)
    if bs_m5 is None:
        g5, g1 = _f(row.get("vr_usd_m5")), _f(row.get("vr_usd_h1"))
        if g5 is not None:
            bs_m5, bs_h1 = g5, (g1 if g1 is not None else bs_h1)
    if bs_m5 is not None:
        if bs_m5 < 1.0 and bs_h1 is not None and bs_h1 < 1.0:
            if vr is not None and vr < 0.8:
                return "FF4"
            return "FF1"
    if vr is not None and vr < 0.5:
        return "FF2"
    if rsi is not None and rsi < 45 and pc1 is not None and pc1 < 0 and bs_m5 is not None and bs_m5 < 1.0:
        return "FF3"
    return None


def load_snapshots(path=SHADOW):
    """Baris snapshot terurut ts, dedupe lintas-restart per (token16, bar_ts):
    SEEN hidup di memori proses engine, restart mengulang baris sama → simpan
    yang PALING AWAL saja (keputusan paling awal = paling jujur)."""
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if _f(d.get("ts")) is None:
                continue
            rows.append(d)
    rows.sort(key=lambda d: float(d["ts"]))
    seen, uniq = set(), []
    for d in rows:
        k = (str(d.get("token16") or ""), round(_f(d.get("bar_ts")) or 0.0, 6))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(d)
    return uniq


def load_closes(path=JOURNAL):
    """SELL nyata per token16: [(ts, outcome_pct, symbol)] urut waktu."""
    per = {}
    if not os.path.exists(path):
        return per
    with open(path, encoding="utf-8-sig", errors="ignore") as f:
        for r in csv.DictReader(f):
            if (r.get("event_kind") or "") != "SELL":
                continue
            ts, pct = _f(r.get("ts")), _f(r.get("outcome_pct"))
            if ts is None or pct is None:
                continue
            per.setdefault((r.get("token") or "")[:16], []).append(
                (ts, pct, r.get("symbol") or ""))
    for k in per:
        per[k].sort(key=lambda t: t[0])
    return per


def would_pct_of(row: dict) -> float | None:
    """% hipotetis kalau exit di harga snapshot (live_px saat keputusan)."""
    entry, live = _f(row.get("entry_px")), _f(row.get("live_px"))
    if not entry or not live:
        return None
    return (live / entry - 1.0) * 100.0


def join(snapshots, closes):
    """Trigger -> SELL nyata pertama sesudahnya (<= MATCH_MAX_S)."""
    out = []
    for d in snapshots:
        rule = rule_of(d)
        if rule is None:
            continue
        tok, ts = str(d.get("token16") or ""), float(d["ts"])
        wp = would_pct_of(d)
        if wp is None:
            continue
        rec = dict(d)
        rec["rule"], rec["would_pct"] = rule, round(wp, 3)
        cand = [c for c in closes.get(tok, []) if ts <= c[0] <= ts + MATCH_MAX_S]
        if cand:
            c = cand[0]
            rec["actual_pct"] = round(c[1], 3)
            rec["actual_iso"] = time.strftime("%d/%m %H:%M", time.localtime(c[0]))
            rec["hold_h"] = round((c[0] - ts) / 3600.0, 2)
        out.append(rec)
    return out


def _stat(rows):
    if not rows:
        return "n=0"
    w = [_f(r["would_pct"]) for r in rows]
    a = [_f(r["actual_pct"]) for r in rows]
    sv = [CAPITAL * (x - y) / 100.0 for x, y in zip(w, a)]  # + = kandidat hemat
    return ("n=%d | kandidat %+.1f%% | nyata %+.1f%% | beda %+.1f pp (kandidat−nyata) | "
            "hemat $%+.0f | kandidat menang %d/%d"
            % (len(rows), stx.mean(w), stx.mean(a), stx.mean(w) - stx.mean(a),
               sum(sv), sum(1 for v in sv if v > 0), len(sv)))


def main():
    snap, closes = load_snapshots(), load_closes()
    print("=== IND-EXIT OOS REPORT — K183 (16/11, exit flow-flip) ===")
    print("snapshot: %s (%d baris unik) | SELL nyata: %d token"
          % (os.path.relpath(SHADOW, ROOT), len(snap), len(closes)))
    if not snap:
        print("\nBelum ada snapshot (K143 baru). Kumpulkan dulu, jalankan lagi nanti.")
        return 0
    joined = join(snap, closes)
    trig_n = {}
    for r in joined:
        trig_n[r["rule"]] = trig_n.get(r["rule"], 0) + 1
    print("trigger kandidat: %s" % (trig_n or "nol — data belum memicu aturan manapun"))
    matched = [r for r in joined if r.get("actual_pct") is not None]
    rules = {}
    for r in matched:
        rules.setdefault(r["rule"], []).append(r)
    print("\n-- per aturan (hanya yg sudah ketemu SELL nyata) --")
    for rule in sorted(rules):
        print("  %-4s %s" % (rule, _stat(rules[rule])))
    if not matched:
        print("\nBelum ada pasangan trigger→SELL. Baris trigger tanpa SELL:")
        for r in joined[:10]:
            print("  %-4s %-10s %s would %+.1f%% (pnl snap %+.1f%%)"
                  % (r["rule"], r.get("symbol", ""), r.get("iso", ""),
                     r["would_pct"], _f(r.get("pnl_pct")) or 0.0))
    if matched:
        ts = sorted(_f(r["ts"]) for r in matched)
        cut = ts[len(ts) // 2]
        tr = [r for r in matched if _f(r["ts"]) < cut]
        oo = [r for r in matched if _f(r["ts"]) >= cut]
        print("\n-- OOS split-waktu (potong di tengah %s) --"
              % time.strftime("%d/%m %H:%M", time.localtime(cut)))
        print("  TRAIN %s" % _stat(tr))
        print("  OOS   %s" % _stat(oo))
        warn = []
        if len(tr) < 10 or len(oo) < 10:
            warn.append("n<10 per sisi -> BELUM boleh disimpulkan (target 20-30 event)")
        print("  [WARN] %s" % "; ".join(warn) if warn else
              "  Catatan: baru sah dipakai kalau tanda 'beda' sama di TRAIN & OOS.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
