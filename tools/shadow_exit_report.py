# -*- coding: utf-8 -*-
"""tools/shadow_exit_report.py (13/10) — laporan bayangan exit (UJI FORWARD).

Menjawab SATU pertanyaan: kalau aturan kandidat (LQ / TR8-12 / NOMFE) dipakai
sebagai exit, apakah hasilnya lebih baik dari exit nyata engine?

Cara: join logs/regime_shadow_exit.jsonl (baris "would-exit" dari engine) dengan
SELL nyata pertama di jurnal setelah tiap trigger → bandingkan pct.
  saved_usd = capital * (would_pct - actual_pct) / 100   (positif = bayangan lebih baik)

Aturan bukti (sama dgn kajian 12/10): WAJIB OOS split-waktu; n per sisi >= 10
baru boleh disimpulkan. Baca-saja: tak mengubah apa pun.

Pakai: python tools/shadow_exit_report.py
"""
import csv
import json
import os
import statistics as stx
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SHADOW = os.path.join(ROOT, "logs", "regime_shadow_exit.jsonl")
JOURNAL = os.path.join(ROOT, "logs", "regime_journal.csv")
CAPITAL = 1000.0
MATCH_MAX_S = 7 * 24 * 3600.0


def _f(x):
    try:
        v = float(x)
        return v if v == v else None
    except Exception:
        return None


def load_triggers(path=SHADOW):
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
    # dedupe lintas-restart: set TRIGGERED hidup di memori proses, jadi restart
    # mengulang baris (token, rule, entry) → simpan yang PALING AWAL saja.
    seen, uniq = set(), []
    for d in rows:
        k = (str(d.get("token16") or ""), str(d.get("rule") or ""),
             round(_f(d.get("entry_px")) or 0.0, 12))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(d)
    return uniq


def load_closes(path=JOURNAL):
    """SELL nyata per token: [(ts, outcome_pct, symbol, price)] urut waktu."""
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
                (ts, pct, r.get("symbol") or "", _f(r.get("price"))))
    for k in per:
        per[k].sort(key=lambda t: t[0])
    return per


def join(triggers, closes):
    """Trigger -> SELL nyata pertama sesudahnya (<= MATCH_MAX_S)."""
    out = []
    for d in triggers:
        tok, ts = str(d.get("token16") or ""), float(d["ts"])
        cand = [c for c in closes.get(tok, []) if ts <= c[0] <= ts + MATCH_MAX_S]
        rec = dict(d)
        if cand:
            c = cand[0]
            rec["actual_pct"] = round(c[1], 3)
            rec["actual_iso"] = time.strftime("%d/%m %H:%M", time.localtime(c[0]))
            rec["hold_h"] = round((c[0] - ts) / 3600.0, 2)
        out.append(rec)
    return out


def _stat(rows):
    """Ringkas satu himpunan. KONVENSI TANDA (13/10, diperbaiki):
    `hemat` = capital*(bayangan - nyata)/100 → POSITIF = bayangan lebih baik.
    Sebelumnya rumusnya (nyata - bayangan) sehingga label "hemat"/"menang"
    TERBALIK dari maksud docstring — laporan forward bisa salah arah.
    """
    if not rows:
        return "n=0"
    w = [_f(r["would_pct"]) for r in rows]
    a = [_f(r["actual_pct"]) for r in rows]
    sv = [CAPITAL * (x - y) / 100.0 for x, y in zip(w, a)]   # + = bayangan hemat
    return ("n=%d | bayangan %+.1f%% | nyata %+.1f%% | beda %+.1f pp (bayangan−nyata) | "
            "hemat $%+.0f | bayangan menang %d/%d"
            % (len(rows), stx.mean(w), stx.mean(a), stx.mean(w) - stx.mean(a),
               sum(sv), sum(1 for v in sv if v > 0), len(sv)))


def main():
    trig, closes = load_triggers(), load_closes()
    print("=== SHADOW-EXIT REPORT (13/10) ===")
    print("file: %s" % SHADOW)
    print("trigger tercatat: %d | token dgn SELL nyata: %d" % (len(trig), len(closes)))
    if not trig:
        print("\nBelum ada baris (engine baru di-restart 13/10). Cek lagi setelah "
              "1-2 siklus; baris muncul saat posisi kena salah satu aturan.")
        return 0
    joined = join(trig, closes)
    matched = [r for r in joined if r.get("actual_pct") is not None]

    rules = {}
    for r in matched:
        rules.setdefault(r["rule"], []).append(r)
    print("\n-- per aturan (hanya yg sudah ketemu SELL nyata) --")
    for rule in sorted(rules):
        print("  %-6s %s" % (rule, _stat(rules[rule])))
    lanes = {}
    for r in matched:
        k = str(r.get("lane") or "live")
        lanes[k] = lanes.get(k, 0) + 1
    print("  lane: %s" % lanes)

    openrows = [r for r in joined if r.get("actual_pct") is None]
    if openrows:
        print("\n-- belum ada SELL nyata (posisi masih hidup / belum exit): %d baris --"
              % len(openrows))
        for r in openrows[:10]:
            print("  %-6s %-10s %s would %+.1f%% (px %.6g)"
                  % (r["rule"], r.get("symbol", ""), r.get("iso", ""),
                     _f(r["would_pct"]) or 0.0, _f(r.get("live_px")) or 0.0))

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
            warn.append("n<10 per sisi -> BELUM boleh disimpulkan")
        if warn:
            print("  [WARN] %s (target: 20-30 event)" % "; ".join(warn))
        else:
            print("  Catatan: baru sah dipakai kalau tanda 'selisih' sama di TRAIN & OOS.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
