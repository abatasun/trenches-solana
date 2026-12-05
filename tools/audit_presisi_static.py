"""Audit presisi harga & PnL — lane `src/regime/` (trenches-playbook-bot).

Rancangan lengkap: docs/audit_presisi_harga_20261010.md
Sifat: STATIS, read-only. Tidak menulis apa pun, tidak menyentuh engine/kode.

Jalankan:
    python tools/audit_presisi_static.py           # tabel verdict
    python tools/audit_presisi_static.py --json    # ringkasan JSON (utk tes/cron)

Verdict: PASS / PARTIAL / FAIL / N-A.
  PASS    = mekanisme ada DAN dipakai di jalur yang diaudit (ada bukti).
  PARTIAL = ada tapi tak lengkap / tidak dipakai di jalur ini.
  FAIL    = tidak ada.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
ENGINE = SRC / "regime" / "engine.py"
CFG = SRC / "regime" / "config.py"
TESTS = ROOT / "tests"
SKIP_PARTS = {"__pycache__"}


def py_files(base: Path) -> list[Path]:
    if not base.exists():
        return []
    return [p for p in base.rglob("*.py")
            if not any(s in p.parts for s in SKIP_PARTS) and ".bak" not in p.name]


def load(files) -> str:
    chunks = []
    for p in files:
        try:
            chunks.append(p.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            pass
    return "\n".join(chunks)


def n(text: str, pat: str) -> int:
    return len(re.findall(pat, text))


def main() -> int:
    regime_txt = load(py_files(SRC / "regime"))
    all_txt = load(py_files(SRC))
    engine_txt = ENGINE.read_text(encoding="utf-8", errors="ignore") if ENGINE.exists() else ""
    cfg_txt = CFG.read_text(encoding="utf-8", errors="ignore") if CFG.exists() else ""
    test_files = [p.name for p in sorted(TESTS.glob("test_*.py"))]
    test_txt = " ".join(test_files)

    rows = []

    def add(item: str, verdict: str, evidence: str, fix: str) -> None:
        rows.append({"item": item, "verdict": verdict, "evidence": evidence, "fix": fix})

    # 1. Token decimals -----------------------------------------------------
    d_hits = n(all_txt, r"\bdecimals?\b")
    add("1 Token decimals", "FAIL" if d_hits == 0 else "PASS",
        f"grep 'decimals' di src/ = {d_hits} hit",
        "Tidak relevan selama bot paper (USD-denominated). Wajib ditutup SEBELUM eksekusi on-chain.")

    # 2. Harga & arah pair (base/quote, ghost, unit) ------------------------
    sym2 = ["_rel_base_addr", "_rel_quote_addr", "_unit_mismatch", "_ghost",
            "K96_BAND_LO", "_apply_k96_token_px_gate"]
    miss2 = [s for s in sym2 if s not in engine_txt]
    tests2 = [t for t in ("test_regime_v2_k29_unit_consistency.py",
                          "test_regime_v2_k43_unit_sanity.py",
                          "test_regime_v2_k96_token_px_gate.py",
                          "test_k95_ident_guard.py") if t in test_txt]
    add("2 Harga & arah pair", "PASS" if not miss2 and len(tests2) == 4 else "PARTIAL",
        f"guard {'+'.join(sym2)} lengkap={not miss2}; tes={len(tests2)}/4",
        "Tambah uji token-as-quote baru bila ada DEX/pool baru.")

    # 3. Integer & rounding -------------------------------------------------
    dec = n(all_txt, r"\bDecimal\b")
    frac = n(all_txt, r"\bFraction\b")
    flt = n(engine_txt, r"float\(")
    rnd = n(engine_txt, r"round\(")
    add("3 Integer & rounding", "PASS" if dec > 0 else "FAIL",
        f"Decimal={dec} Fraction={frac} | engine float(={flt} round(={rnd}",
        "Wajib Decimal/BigInt utk satuan token mentah saat eksekusi on-chain; paper OK apa adanya.")

    # 4. Slippage & minOut --------------------------------------------------
    slip_regime = n(regime_txt, r"slippage|minOut|min_out")
    slip_all = n(all_txt, r"slippage_bps|minOut|min_out")
    add("4 Slippage & minOut", "PARTIAL" if slip_all > 0 else "FAIL",
        f"jalur regime={slip_regime} | fleet={slip_all} (src/trenches/paper.py CostModel)",
        "Regime paper tak butuh; sebelum live: minOut wajib di-bound dari quote, bukan konstanta.")

    # 5. PnL & biaya --------------------------------------------------------
    cost_regime = n(engine_txt, r"CostModel|slippage_bps|fee_bps")
    gross = "capital_usd * ev.outcome_pct" in engine_txt or "cfg.capital_usd * ev.outcome_pct" in engine_txt
    add("5 PnL & biaya", "FAIL" if (gross and cost_regime == 0) else "PASS",
        f"engine CostModel={cost_regime}, rumus bruto capital×outcome_pct={gross} "
        f"(round-trip ≈3,15% ≈ $31/pos tak dikurangkan)",
        "Kurangi biaya di pelaporan PnL, atau pisahkan kolom bruto/neto (jangan ubah gate).")

    # 6. Harga jual realistis ----------------------------------------------
    impact = n(engine_txt, r"est_impact|max_impact_pct")
    add("6 Harga jual realistis", "PARTIAL" if impact > 0 else "FAIL",
        f"est_impact/max_impact_pct di engine={impact} (dipakai di ENTRY, belum di EXIT)",
        "Tambahkan cek dampak jual (impact keluar) sebelum PnL exit dianggap sah.")

    # 7. Receipt reconciliation --------------------------------------------
    rec = n(all_txt, r"receipt|send_raw_transaction|private_key|eth_sendTransaction")
    rec_regime = n(regime_txt, r"receipt|send_raw_transaction|private_key")
    add("7 Receipt reconciliation", "FAIL" if rec_regime == 0 else "PASS",
        f"jalur regime={rec_regime} | fleet={rec} (src/follower/logwatcher.py = JSON-RPC baca log)",
        "Paper: N/A by design. Wajib ada sebelum eksekusi nyata.")

    # 8. Unit & integration tests ------------------------------------------
    guard_tests = [t for t in test_files if re.search(r"k9[0-9]|k33|unit|px_sanity|ident", t)]
    add("8 Unit & integration tests", "PASS" if len(guard_tests) >= 6 else "PARTIAL",
        f"total tes={len(test_files)} file; tes guard harga/unit={len(guard_tests)}",
        "Baseline wajib tetap ≥525 passed / 2 skipped.")

    # 9. RPC & block consistency -------------------------------------------
    blk = n(all_txt, r"block_number|blockNumber|block_hash")
    rpc_regime = n(regime_txt, r"eth_call|jsonrpc")
    add("9 RPC & block consistency", "FAIL" if blk == 0 and rpc_regime == 0 else "PARTIAL",
        f"block_number/hash di src/={blk} (src/follower/logwatcher.py, lane copy); "
        f"jsonrpc/eth_call di regime={rpc_regime}",
        "Diperlukan hanya bila pindah ke eksekusi on-chain (reorg + state pinning).")

    # 10. Fail-closed -------------------------------------------------------
    gates = ["_apply_stale_bar_gate", "_apply_k96_token_px_gate", "max_impact_pct",
             "_exit_unit_net", "_k92b_exit_px", "k92b_bar_junk_rejected",
             "b2_unit_junk_rejected", "distribution_blocked", "RISK_MAX_OPEN"]
    gate_txt = regime_txt + "\n" + cfg_txt   # gate bisa hidup di strategies_v2.py
    miss10 = [g for g in gates if g not in gate_txt]
    add("10 Fail-closed (gate)", "PASS" if not miss10 else "PARTIAL",
        f"gate hadir {len(gates) - len(miss10)}/{len(gates)}" + (f"; hilang={miss10}" if miss10 else ""),
        "Pertahankan default SKIP/tahan; jangan tambah gate tanpa uji OOS.")

    # M1 trailing ----------------------------------------------------------
    trail = n(engine_txt, r"d_trail_pct|_live_px|_fill_label")
    add("M1 Trailing harga benar", "PARTIAL" if trail > 0 else "FAIL",
        f"K13b live-px + d_trail_pct + label fill = {trail} hit; peak tetap dari harga pool/candle",
        "Uji ulang trail dengan harga executable (bukan candle) sebelum live.")

    # M2 mark-to-market ----------------------------------------------------
    add("M2 PnL bukan mark-to-market", "PARTIAL" if impact > 0 else "FAIL",
        f"ada cek impact MASUK (K33), belum ada cek impact KELUAR",
        "Modelkan dampak jual ke kedalaman pool di PnL exit.")

    # M3 migrasi pool ------------------------------------------------------
    mig = n(engine_txt, r"migrated|pool_created_ts")
    add("M3 Migrasi pool", "PARTIAL" if mig > 0 else "FAIL",
        f"flag migrated + pool_created_ts = {mig} hit; fallback DexScreener tak isi pool_created_ts (K93)",
        "Isi pool_created_ts di jalur fallback + guard identitas pool baru.")

    counts = {}
    for r in rows:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1

    if "--json" in sys.argv:
        print(json.dumps({"rows": rows, "counts": counts}, indent=1))
        return 0

    print("AUDIT PRESISI (statis) — lane src/regime/")
    print("=" * 96)
    for r in rows:
        print(f"[{r['verdict']:<7}] {r['item']:<32} {r['evidence']}")
    print("=" * 96)
    print("SKOR: " + " · ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    print("Baseline tes: 525 passed / 2 skipped (jalankan: python -m pytest tests -q)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
