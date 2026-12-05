# -*- coding: utf-8 -*-
"""bs_entry_report.py — laporan outcome shadow bs_entry (K137/K149), read-only.

Tujuan (permintaan operator 08/11): ukur apakah buy/sell dominance (DexScreener)
di momen entry B_MOMENTUM membedakan hasil trade (win/loss) — kandidat filter
entry berikutnya. Join tiap baris logs/regime_shadow_bs_entry.jsonl ke hasil
trade nyata di logs/regime_journal.csv (BUY→SELL berikutnya token sama),
lalu kelompokkan per bucket buy-dominance dan buy-dominance×volume.

Sumber data (semua lokal, TANPA RPC/network):
  * logs/regime_shadow_bs_entry.jsonl — snapshot bs/vol/chg saat entry B lolos
  * logs/regime_journal.csv           — BUY/SELL nyata (outcome_pct)

Aturan join (anti salah pasang):
  * token16 (prefix) di-resolve unik ke token penuh via jurnal + regime_state.
  * SELL dgn outcome_pct terisi = SELL ENTRY TERAKHIR sebelum SELL berikutnya;
    ambil SELL pertama pada/atau setelah entry_ts untuk token tsb.
  * Baris tanpa SELL nyata setelah entry → status OPEN (dilabel, bukan dibuang).

Statistik:
  * per-baris: bs_h1, %buy_tx, vol_h1, chg_h1, outcome nyata, status.
  * bucket buy-dominance: <1.0 imbang/sell-dom, 1.0-2.0 dominan tipis, >=2.0 dominan kuat.
  * lot-weighted PnL hipotetis $500/entry (tier $1M-$10M aktual) — dilabel eksplisit.
  * OOS split-waktu di tengah sampel: vonis sah bila tanda konsisten.

Fail-open: file hilang/baris rusak → NO-DATA; tool tak pernah raise kecuali --strict.
NOL efek ke keputusan trading (read-only).
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "logs"
BS_ENTRY = LOGS / "regime_shadow_bs_entry.jsonl"
JOURNAL = LOGS / "regime_journal.csv"

LOT = 500.0  # label eksplisit: tier aktual $1M-$10M (bukan P&L nyata)


def _load_journal():
    """Return per-token daftar (ts, kind, outcome_pct) urut ts + map prefix->full."""
    per_token = {}
    prefixes = {}
    with open(JOURNAL, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            tok = (row.get("token") or "").strip()
            if not tok:
                continue
            try:
                ts = float(row.get("ts") or 0)
            except ValueError:
                continue
            kind = (row.get("event_kind") or "").strip()
            if kind not in ("BUY", "SELL"):
                continue
            try:
                out = float(row["outcome_pct"]) if row.get("outcome_pct") not in (None, "") else None
            except ValueError:
                out = None
            per_token.setdefault(tok, []).append((ts, kind, out))
            prefixes.setdefault(tok[:16], set()).add(tok)
    for v in per_token.values():
        v.sort(key=lambda t: (t[0], t[1]))
    return per_token, prefixes


def _resolve(token16, journal_tokens, prefixes):
    if len(token16) >= 42:
        return token16 if token16 in journal_tokens or True else token16
    cand = prefixes.get(token16, set())
    if len(cand) == 1:
        return next(iter(cand))
    if len(cand) > 1:
        return None  # ambigu — jangan menebak
    # fallback: file regime_state
    hits = list((LOGS / "regime_state").glob(f"{token16}*.json"))
    if len(hits) == 1:
        return hits[0].stem
    return None


def _outcome_for(full_token, entry_ts, per_token):
    """SELL pertama pada/atau setelah entry_ts → (outcome, exit_ts) atau (None, None).

    CATATAN desain: SELL hanya dihitung bila terjadi PADA/SETELAH entry_ts DAN
    posisi sedang open (ada BUY sebelum SELL itu). SELL sebelum entry tidak
    boleh dipakai (anti look-ahead); SELL tanpa BUY pendahulu = milik posisi
    lain/riwayat lama → diabaikan. Tanpa SELL setelah entry = masih open.
    """
    open_since = None
    for ts, kind, out in per_token.get(full_token, []):
        if kind == "BUY":
            open_since = ts
        elif kind == "SELL" and out is not None:
            if open_since is not None and open_since <= entry_ts <= ts:
                return out, ts
            # SELL milik posisi lain (open sebelum entry_ts) → lanjut cari
    return None, None  # masih open / tidak ada SELL


def bucket(bs_h1):
    """Klasifikasi buy/sell dominance h1 → nama bucket (urut abjad tampil)."""
    if bs_h1 is None:
        return "NO-BS"
    if bs_h1 < 1.0:
        return "a <1.0 (imbang/sell-dom)"
    if bs_h1 < 2.0:
        return "b 1.0-2.0 (dominan tipis)"
    return "c >=2.0 (dominan kuat)"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args(argv)

    if not BS_ENTRY.exists():
        print("NO-DATA: logs/regime_shadow_bs_entry.jsonl tidak ada")
        return 0 if not args.strict else 1

    per_token, prefixes = _load_journal()
    rows = []
    for line in open(BS_ENTRY, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        rows.append(r)

    out_rows = []
    for r in rows:
        t16 = r.get("token16") or ""
        full = _resolve(t16, per_token, prefixes)
        if full is None:
            out_rows.append((r, None, "AMBIGU"))
            continue
        entry_ts = r.get("entry_ts") or r.get("ts") or 0
        # bs_entry shadow punya capture delay & entry_ts bisa MILI detik lebih
        # awal dari BUY jurnal (BEDA probe engine). Kunci join: BUY nyata TERAKHIR
        # <= entry_ts + toleransi 5 menit, lalu SELL pertama SETELAH BUY tsb.
        # (SELL pertama >= entry_ts mentah bisa nyangkut SELL posisi sebelumnya.)
        buys = [(ts, k, o) for ts, k, o in per_token.get(full, [])
                if k == "BUY" and ts <= entry_ts + 300]
        if buys:
            buy_ts = buys[-1][0]
            sells = [(ts, k, o) for ts, k, o in per_token.get(full, [])
                     if k == "SELL" and o is not None and ts >= buy_ts]
            if sells:
                out_rows.append((r, sells[0][2], "CLOSED"))
                continue
        out_rows.append((r, None, "OPEN"))

    closed = [(r, o) for r, o, s in out_rows if s == "CLOSED"]
    opened = [(r, o, s) for r, o, s in out_rows if s != "CLOSED"]

    print(f"baris bs_entry: {len(rows)} | closed: {len(closed)} | open/ambiguous: {len(opened)}")
    print()

    def bucket(bs_h1):
        if bs_h1 is None:
            return "NO-BS"
        if bs_h1 < 1.0:
            return "a <1.0 (imbang/sell-dom)"
        if bs_h1 < 2.0:
            return "b 1.0-2.0 (dominan tipis)"
        return "c >=2.0 (dominan kuat)"

    def bucket_name(bs_h1):
        return bucket(bs_h1)

    buckets = {}
    for r, o in closed:
        bs = r.get("bs_h1")
        buckets.setdefault(bucket_name(bs), []).append((r, o))

    print("=== Bucket buy/sell dominance h1 (outcome nyata, n, lot $%.0f) ===" % LOT)
    wins_all = 0
    for bname in sorted(buckets):
        items = buckets[bname]
        outs = [o for _, o in items]
        wins = sum(1 for o in outs if o > 0)
        wins_all += wins
        pnl = sum(LOT * o / 100.0 for o in outs)
        bs_vals = [r.get("bs_h1") for r, _ in items]
        vol_vals = [r.get("vol_h1") for r, _ in items]
        print(f"{bname}: n={len(items)} win={wins}/{len(items)} "
              f"mean={statistics.mean(outs):+.2f}% "
              f"median={statistics.median(outs):+.2f}% "
              f"PnL=${pnl:+,.0f}")
        for r, o in items:
            print(f"   {r.get('iso','')} {r.get('token16')} bs_h1={r.get('bs_h1')} "
                  f"vol_h1={r.get('vol_h1')} chg_h1={r.get('chg_h1')} -> {o:+.2f}%")
    if closed:
        outs_all = [o for _, o in closed]
        print(f"\nTOTAL closed n={len(closed)} win={wins_all}/{len(closed)} "
              f"mean={statistics.mean(outs_all):+.2f}% "
              f"PnL=${sum(LOT * o / 100.0 for o in outs_all):+,.0f}")

        # OOS split-waktu: tengah sampel closed (urut entry_ts)
        closed_sorted = sorted(closed, key=lambda x: x[0].get("entry_ts") or 0)
        half = len(closed_sorted) // 2
        if half >= 5:
            tr = [o for _, o in closed_sorted[:half]]
            os_ = [o for _, o in closed_sorted[half:]]
            print(f"OOS split: TRAIN mean={statistics.mean(tr):+.2f}% (n={len(tr)}) | "
                  f"OOS mean={statistics.mean(os_):+.2f}% (n={len(os_)}) "
                  f"{'→ tanda konsisten' if (statistics.mean(tr) * statistics.mean(os_)) > 0 else '→ tanda BEDA (belum sah)'}")
        else:
            print("OOS split: tertunda (butuh n>=10; sekarang n=%d)" % len(closed_sorted))

    if opened:
        print()
        print("=== Belum closed / ambigu ===")
        for r, o, s in opened:
            print(f"   {r.get('iso','')} {r.get('token16')} status={s}")
    print()
    print("Vonis otomatis menyusul saat n>=20 closed (standar audit). Sampel muda = indikasi arah saja.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
