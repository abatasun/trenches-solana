#!/usr/bin/env python3
"""lessons_phase1.py — loop belajar fase-1 regime (log-only, tanpa ubah gate).

Port pola dari D:/bots/meteora-lp-bot/tools/lessons.py ke unit regime:
unit analisis = SELL per (token, regime) dengan outcome_pct.

Sumber : logs/regime_journal.csv (read-only, tidak pernah ditulis)
Output : data/lessons/phase1_regime.jsonl (append-only, dedupe by rule text)

Aturan disiplin (kanon, sama dgn fase-1 meteora):
- Log-only: TIDAK mengubah gate/behavior regime_live.py. Promosi rule
  → keputusan manusia saat konsol K-ajian.
- Kategori outcome (selaras GOOD_PCT=5 lessons meteora):
  good >= +5% ; neutral 0..5 (di-skip) ; poor >= -5% ; bad < -5%.
- Ekor risiko: outcome <= EKOR_PCT (-35%) dicatat terpisah (temuan risk).
- Data-integrity: SELL tanpa entry_cost_pct/exit_cost_pct → lesson
  data_quality (lesson ledger regime sudah membuktikan pola ini berulang).

Pemanggil: cron script-only (no_agent) — TIDAK dipanggil inline dari
regime_live.py supaya engine live tidak tersentuh sama sekali.

Usage: python scripts/lessons_phase1.py [--once] [--window-days 30]
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOURNAL = os.path.join(ROOT, "logs", "regime_journal.csv")
LESSONS_PATH = os.path.join(ROOT, "data", "lessons", "phase1_regime.jsonl")

GOOD_PCT = 5.0       # >= +5% = good
POOR_PCT = -5.0      # >= -5% = poor, di bawahnya = bad
EKOR_PCT = -35.0     # ekor risiko ekstrem (lesson ledger: 58/473 SELL)
MIN_N_REGIME = 5     # cluster per-regime butuh n >= 5
MIN_N_REASON = 8     # cluster per-exit_reason butuh n >= 8

SELL_KIND = "SELL"
LEVEL_REASONS = ("TRAIL", "TRAIL_LIVE", "TP", "TP_LIVE", "SL", "SL_LIVE",
                 "NOMFE", "NOMFE_LIVE")


def _f(x) -> float | None:
    try:
        v = float(x)
        return v
    except (TypeError, ValueError):
        return None


def parse_journal(window_days: int = 30) -> list:
    """Baca journal CSV, kembalikan SELL (dengan outcome_pct) dalam window."""
    cutoff = time.time() - window_days * 86400
    rows = []
    if not os.path.exists(JOURNAL):
        return rows
    with open(JOURNAL, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            if r.get("event_kind") != SELL_KIND:
                continue
            try:
                ts = float(r.get("ts") or 0)
            except (TypeError, ValueError):
                continue
            if ts < cutoff:
                continue
            pct = _f(r.get("outcome_pct"))
            if pct is None:
                continue
            rows.append({
                "ts": ts,
                "token": r.get("token") or "?",
                "symbol": r.get("symbol") or "?",
                "regime": r.get("regime") or "?",
                "exit_reason": r.get("exit_reason") or "?",
                "pct": pct,
                "entry_cost_pct": _f(r.get("entry_cost_pct")),
                "exit_cost_pct": _f(r.get("exit_cost_pct")),
                "exit_latency_s": _f(r.get("exit_latency_s")),
            })
    return rows


def categorize(pct: float) -> str:
    if pct >= GOOD_PCT:
        return "good"
    if pct >= 0:
        return "neutral"  # v1: tanpa data fee akrual per posisi → skip
    if pct >= POOR_PCT:
        return "poor"
    return "bad"


def _rule_for_cluster(label: str, clean: list, kind: str) -> dict | None:
    """Rule teks untuk satu cluster (per-regime atau per-exit_reason)."""
    n = len(clean)
    pcts = [r["pct"] for r in clean]
    mean = sum(pcts) / n
    n_good = sum(1 for p in pcts if p >= GOOD_PCT)
    n_bad = sum(1 for p in pcts if p < POOR_PCT)
    negatives = [p for p in pcts if p < 0]
    positives = [p for p in pcts if p > 0]
    rule = None
    verdict = None
    if n >= MIN_N_REGIME and not positives and negatives:
        verdict = "AVOID"
        rule = (f"{label}: {n}/{n} SELL outcome negatif (rata {mean:+.1f}%) "
                f"— edge tidak terbukti di window ini; jangan naikkan size.")
    elif n >= MIN_N_REGIME and not negatives and n_good >= max(1, n // 2):
        verdict = "KEEP"
        rule = (f"{label}: {n_good}/{n} SELL good, tanpa negatif "
                f"(rata {mean:+.1f}%) — sumber sinyal sehat.")
    elif n >= MIN_N_REGIME and n_good and n_bad:
        verdict = "MIXED"
        rule = (f"{label}: {n_good} good vs {n_bad} bad (rata {mean:+.1f}%) "
                f"— butuh filter tambahan sebelum percaya.")
    if not rule:
        return None
    return {
        "ts": time.time(), "kind": kind, "cluster": label,
        "n": n, "n_good": n_good, "n_bad": n_bad,
        "mean_pct": round(mean, 2), "verdict": verdict, "rule": rule,
        "tags": [verdict.lower() if verdict else "info", kind],
    }


def derive_lessons(rows: list) -> list:
    """Cluster SELL → rule teks. Log-only, tanpa ubah gate."""
    lessons = []
    # 1) Cluster per regime
    by_regime = defaultdict(list)
    by_reason = defaultdict(list)
    for r in rows:
        r["cat"] = categorize(r["pct"])
        by_regime[r["regime"]].append(r)
        by_reason[r["exit_reason"]].append(r)
    for regime, rs in sorted(by_regime.items()):
        if l := _rule_for_cluster(f"REGIME {regime}", rs, "regime_rule"):
            lessons.append(l)
    # 2) Cluster per exit_reason (butuh n lebih besar)
    for reason, rs in sorted(by_reason.items()):
        if l := _rule_for_cluster(f"EXIT {reason}", rs, "exit_rule"):
            lessons.append(l)
    # 3) Ekor risiko: outcome ekstrem (temuan risk, selalu dicatat)
    ekors = [r for r in rows if r["pct"] <= EKOR_PCT]
    if len(ekors) >= 2:
        mean = sum(r["pct"] for r in ekors) / len(ekors)
        lessons.append({
            "ts": time.time(), "kind": "ekor_risiko", "n": len(ekors),
            "mean_pct": round(mean, 2),
            "rule": (f"EKOR: {len(ekors)} SELL outcome <= {EKOR_PCT:+.0f}% "
                     f"(rata {mean:+.1f}%) — cek apakah trail/SL menutup "
                     f"sebelum degradasi likuiditas."),
            "tags": ["ekor", "risk"],
        })
    # 4) Data-integrity: SELL tanpa biaya lengkap (pola berulang di ledger)
    no_cost = [r for r in rows
               if r["entry_cost_pct"] is None or r["exit_cost_pct"] is None]
    if no_cost:
        lessons.append({
            "ts": time.time(), "kind": "data_integrity", "n": len(no_cost),
            "rule": (f"DATA: {len(no_cost)} SELL tanpa entry/exit_cost_pct "
                     f"— NET tidak bisa dihitung; cek instrumentation biaya."),
            "tags": ["data_quality"],
        })
    # 5) Latensi exit: SELL ber-level tanpa exit_latency_s = gap ukur
    lat_gap = [r for r in rows
               if r["exit_reason"] in LEVEL_REASONS
               and r["exit_latency_s"] is None]
    if len(lat_gap) >= 3:
        lessons.append({
            "ts": time.time(), "kind": "exit_latency_gap", "n": len(lat_gap),
            "rule": (f"LATENSI: {len(lat_gap)} SELL ber-level tanpa "
                     f"exit_latency_s — ukuran delay trigger→fill kosong."),
            "tags": ["data_quality", "latency"],
        })
    return lessons


def _load_seen_rules() -> set:
    seen = set()
    if os.path.exists(LESSONS_PATH):
        with open(LESSONS_PATH, encoding="utf-8") as f:
            for line in f:
                try:
                    seen.add(json.loads(line).get("rule"))
                except json.JSONDecodeError:
                    continue
    return seen


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--window-days", type=int, default=30)
    args = ap.parse_args(argv)

    rows = parse_journal(args.window_days)
    if not rows:
        return 0  # belum ada SELL = diam (silent watchdog)
    lessons = derive_lessons(rows)
    if not lessons:
        return 0
    seen = _load_seen_rules()
    new = [l for l in lessons if l["rule"] not in seen]
    if not new:
        return 0
    os.makedirs(os.path.dirname(LESSONS_PATH), exist_ok=True)
    with open(LESSONS_PATH, "a", encoding="utf-8") as f:
        for l in new:
            f.write(json.dumps(l) + "\n")
    print(f"[lessons-phase1] {len(new)} pelajaran baru (log-only):")
    for l in new:
        print(f"  - {l['rule']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
