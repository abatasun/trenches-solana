# -*- coding: utf-8 -*-
"""C3 — ringkasan logs/regime_onchain_shadow.jsonl (bukti kualitas harga node).

Tujuan: sebelum kolom on-chain dipakai utk APA PUN (apalagi gate), kita harus
punya angka: berapa sampel terbaca, berapa % OK, sebaran dev% vs acuan
ETH-terms/USD-terms/API, dan alasan FAIL tersering.

Pakai: python tools/c_onchain_shadow_report.py [path.jsonl]
"""
from __future__ import annotations

import json
import statistics as st
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT = ROOT / "logs" / "regime_onchain_shadow.jsonl"


def pct(xs, p):
    if not xs:
        return None
    xs = sorted(xs)
    k = min(len(xs) - 1, max(0, int(round((p / 100.0) * (len(xs) - 1)))))
    return xs[k]


def fmt(x):
    return "—" if x is None else f"{x:+.4f}%"


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    if not path.exists():
        print(f"[C3] belum ada file: {path} (normal bila engine belum di-restart)")
        return 0
    rows, bad = [], 0
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:                                    # noqa: BLE001
            bad += 1
    print(f"[C3] file    : {path}")
    print(f"[C3] baris   : {len(rows)} valid, {bad} rusak "
          f"({path.stat().st_size} byte)")
    if not rows:
        return 0
    vc = Counter(r.get("verdict") for r in rows)
    print(f"[C3] verdict : " + " · ".join(f"{k}={v}" for k, v in vc.most_common()))
    print(f"[C3] kind    : {dict(Counter(r.get('kind') for r in rows))}")
    print(f"[C3] quote   : {dict(Counter(r.get('quote_kind') for r in rows))}")
    tok = {(r.get("token16"), r.get("symbol")) for r in rows}
    print(f"[C3] token   : {len(tok)} unik · cycle: "
          f"{len({r.get('cycle') for r in rows})} · ev_kind: "
          f"{dict(Counter(r.get('ev_kind') for r in rows))}")
    for key, label in (("dev_onchain_pct", "HARD (ETH/USD-terms)"),
                       ("dev_usd_pct", "ADVISORY (priceUsd DS)"),
                       ("dev_api_pct", "vs harga yg dipakai bot"),
                       ("tick_dev_pct", "sqrt vs tick")):
        xs = [abs(float(r[key])) for r in rows if r.get(key) is not None]
        if not xs:
            print(f"[C3] {label:<26}: —")
            continue
        print(f"[C3] {label:<26}: n={len(xs)} median={fmt(st.median(xs))} "
              f"p90={fmt(pct(xs, 90))} max={fmt(max(xs))}")
    reasons = Counter()
    for r in rows:
        for x in (r.get("reasons") or []):
            reasons[str(x)[:60]] += 1
    if reasons:
        print("[C3] alasan FAIL teratas:")
        for k, v in reasons.most_common(6):
            print(f"      {v:>5}x  {k}")
    errs = Counter(str(r.get("err"))[:60] for r in rows if r.get("err"))
    if errs:
        print("[C3] err teratas:")
        for k, v in errs.most_common(5):
            print(f"      {v:>5}x  {k}")
    print("[C3] sampel terakhir:")
    for r in rows[-3:]:
        print(f"      c{r.get('cycle')} {r.get('symbol')} {str(r.get('token16'))[:12]} "
              f"px={r.get('px_onchain')} hard={fmt(r.get('dev_onchain_pct'))} "
              f"usd={fmt(r.get('dev_usd_pct'))} → {r.get('verdict')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
