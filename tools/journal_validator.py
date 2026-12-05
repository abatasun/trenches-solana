# -*- coding: utf-8 -*-
"""K80 — Journal Data Validator (17/09) — sidecar-aware sejak 10/10.

Kontrak kolom journal (TERTULIS setelah bug inflasi 100x):
  - BUY  : usd = MODAL ($1000/posisi), outcome_pct = kosong
  - SELL : usd = PnL SIGNED (dolar, hasil modal $1000),
           outcome_pct = persen hasil
  - NOTE : usd = 0
Validator memeriksa kontrak ini + guard outlier + reconcile.
Semua dashboard/cron yang membaca journal WAJIB memanggil
validate_journal() dan menampilkan hasilnya.

[10/10] Aturan repo "konsumen jurnal wajib usd_real": ringkasan PnL sekarang
memakai kolom usd_real (sidecar `logs/regime_journal_corrections.csv`) sebagai
angka OTORITATIF, dan tetap menyimpan versi as-written untuk audit:
    summary["pnl_usd"]      = Σ usd_real   (otoritatif)
    summary["pnl_usd_raw"]  = Σ usd as-written
    report["corrected_rows"] = jumlah baris yang dikoreksi sidecar
Bug yang dicegah: 6 baris (1 phantom K92b2 0x385f4f +235.154,19; 5 baris
unit-mismatch −$1.000) membuat ringkasan berbunyi −$10.665 padahal benar −$5.666.
"""
import csv
from typing import List, Dict, Any, Optional

MAX_ABS_OUTCOME = 10000.0      # K71e parity
CAPITAL = 1000.0               # paper modal per posisi
TOLERANCE = 0.05               # 5% toleransi |usd| vs |outcome|/100*capital
JOURNAL_DEFAULT = "logs/regime_journal.csv"

try:                            # sidecar opsional: absen = fail-safe (no-op)
    from journal_sidecar import load_corrections, usd_real
except ImportError:             # pragma: no cover
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from journal_sidecar import load_corrections, usd_real

try:                            # [10/10] biaya & PnL neto (audit presisi #5)
    from pnl_net import cost_pct_of, CAPITAL as _CAP
except ImportError:             # pragma: no cover
    cost_pct_of = None

    def _fallback_cost(row):
        return 3.5, True


def validate_journal(rows: List[Dict[str, Any]],
                     corr: Optional[Dict[Any, float]] = None) -> Dict[str, Any]:
    """Validasi baris journal regime/follower. Return report dict.

    corr=None → muat sidecar koreksi kanonik (fail-safe {} bila file hilang).
    Baris tanpa (ts, token) valid tidak terpengaruh (usd_real = as-written).
    """
    if corr is None:
        corr = load_corrections()
    report = {
        "total_rows": len(rows),
        "sells": 0,
        "skipped_outlier": 0,
        "degenerate_rows": 0,          # [10/10] SELL tanpa outcome_pct (cacat)
        "corrected_rows": 0,
        "contract_violations": [],
        "summary": {},
    }
    sells = []
    for r in rows:
        if r.get("event_kind") != "SELL":
            continue
        # [10/10] SELL tanpa outcome_pct = baris cacat (mis. FAMI $0) — bukan
        # close nyata; jangan disamakan dengan close $0 yang bawa kolom biaya.
        if not str(r.get("outcome_pct") or "").strip():
            report["degenerate_rows"] += 1
            continue
        try:
            outcome = float(r.get("outcome_pct") or 0)
            usd = float(r.get("usd") or 0)
        except (TypeError, ValueError):
            report["degenerate_rows"] += 1
            continue
        ts = r.get("ts")
        tok = r.get("token") or ""
        try:
            usd_r = float(usd_real(corr, ts, tok, usd))
        except Exception:
            usd_r = usd
        if usd_r != usd:
            report["corrected_rows"] += 1
        sells.append({"outcome": outcome, "usd": usd, "usd_real": usd_r,
                      "symbol": r.get("symbol", "?"),
                      "cost_pct": (cost_pct_of(r) if cost_pct_of else _fallback_cost(r))[0],
                      "cost_fb": (cost_pct_of(r) if cost_pct_of else _fallback_cost(r))[1]})

        # Guard outlier (K71e parity) — kriteria tetap |outcome| (bukan usd:
        # kemenangan 10x sah punya usd besar; jangan sampai tersaring).
        if abs(outcome) > MAX_ABS_OUTCOME:
            report["skipped_outlier"] += 1
            continue

        # Contract check: SELL usd as-written harus ≈ outcome/100 × CAPITAL
        expected = abs(outcome) / 100.0 * CAPITAL
        if expected > 0:
            err = abs(abs(usd) - expected) / expected
            if err > TOLERANCE and abs(outcome) > 1.0:
                report["contract_violations"].append({
                    "symbol": r.get("symbol", "?"),
                    "usd": usd, "outcome_pct": outcome,
                    "implied_capital": round(abs(usd) / (abs(outcome) / 100.0), 0),
                })

    report["sells"] = len(sells)
    clean = [s for s in sells if abs(s["outcome"]) <= MAX_ABS_OUTCOME]
    wins = [s for s in clean if s["usd_real"] > 0]
    losses = [s for s in clean if s["usd_real"] <= 0]
    gw = sum(s["usd_real"] for s in wins)
    gl = abs(sum(s["usd_real"] for s in losses))
    pnl = gw - gl
    pnl_raw = sum(s["usd"] for s in clean)
    cost_usd = sum(_CAP * s["cost_pct"] / 100.0 for s in clean)
    n_fb = sum(1 for s in clean if s["cost_fb"])
    report["summary"] = {
        "n": len(clean),
        "winrate_pct": round(len(wins) / len(clean) * 100, 1) if clean else 0.0,
        "profit_factor": round(gw / gl, 2) if gl else None,
        "pnl_usd": round(pnl, 0),            # otoritatif (usd_real)
        "pnl_usd_raw": round(pnl_raw, 0),    # as-written, untuk audit
        "cost_usd": round(cost_usd, 0),      # [10/10] biaya all-in ec+xc
        "pnl_net": round(pnl - cost_usd, 0),  # NETO = bruto − biaya
        "n_cost_fallback": n_fb,
        "gross_win": round(gw, 0),
        "gross_loss": round(gl, 0),
    }
    return report


def validate_journal_file(path: str) -> Dict[str, Any]:
    with open(path, encoding="utf-8-sig", errors="ignore") as f:
        rows = list(csv.DictReader(f))
    return validate_journal(rows)


def format_report(rep: Dict[str, Any]) -> str:
    s = rep["summary"]
    lines = [
        f"[K80 VALIDATOR] rows={rep['total_rows']} sells={rep['sells']} "
        f"outlier_skip={rep['skipped_outlier']} "
        f"contract_violations={len(rep['contract_violations'])} "
        f"sidecar_corrected={rep.get('corrected_rows', 0)}",
        f"[K80 VALIDATOR] n={s['n']} WR={s['winrate_pct']}% "
        f"PF={s['profit_factor']} PnL=${s['pnl_usd']:+.0f} "
        f"(as-written ${s.get('pnl_usd_raw', 0):+.0f})",
        f"[K80 VALIDATOR] NETO=${s.get('pnl_net', 0):+.0f} "
        f"(biaya -${abs(s.get('cost_usd', 0)):,.0f} dari {s['n']} posisi; "
        f"fallback {s.get('n_cost_fallback', 0)} baris tanpa ec/xc)",
    ]
    if rep["contract_violations"]:
        for v in rep["contract_violations"][:5]:
            lines.append(f"[K80 WARN] {v['symbol']}: usd={v['usd']} "
                         f"outcome={v['outcome_pct']}% implied_cap=${v['implied_capital']}")
    return "\n".join(lines)


if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else JOURNAL_DEFAULT
    print(format_report(validate_journal_file(path)))
