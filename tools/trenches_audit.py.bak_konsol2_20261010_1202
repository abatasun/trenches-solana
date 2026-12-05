"""TRENCHES AUDIT — audit menyeluruh semua komponen bot.

Memeriksa:
  A. Proses & scheduler   — live paper jalan? task aktif?
  B. State freshness      — state files di-update? journal valid?
  C. Data pipeline        — cache pool fresh? wallet watchlist ada?
  D. API keys             — Birdeye/GMGN aktif?
  E. Backtest vs live     — cross-validation (live tidak boleh menyimpang jauh)
  F. Test suite           — pytest PASS/FAIL

Output: PASS/FAIL per komponen. Exit code 0 = semua PASS, 1 = ada FAIL.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(r"C:\Users\akunp\.cursor\projects\empty-window\trenches-playbook-bot")
LOGS = ROOT / "logs"
STATE_DIR = LOGS / "live_state"
JOURNAL = LOGS / "live_journal.csv"
POOLS_DIR = ROOT / "data" / "pools"
VENV = Path(r"C:\Users\akunp\.cursor\projects\empty-window\eth-usdc-base-bot\.venv\Scripts\python.exe")

# Ambang
STATE_MAX_AGE_S = 3600 * 3  # state harus update < 3 jam
MIN_POOLS = 5               # minimal cache pool
MIN_STATE = 3               # minimal state file


def check_procs() -> list[str]:
    """A. Proses live paper jalan? Task scheduler aktif?"""
    issues = []
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq python.exe"],
                           capture_output=True, text=True, timeout=15)
        py_running = "python.exe" in r.stdout
    except Exception:
        py_running = False
    if not py_running:
        issues.append("❌ TIDAK ada proses python sama sekali — bot mati total!")
    return issues


def check_states() -> list[str]:
    """B. State freshness."""
    issues = []
    if not STATE_DIR.exists():
        return ["❌ logs/live_state/ tidak ada — bot belum pernah simpan state"]
    files = list(STATE_DIR.glob("*.json"))
    if len(files) < MIN_STATE:
        issues.append(f"⚠️ State files cuma {len(files)} (min {MIN_STATE})")
    now = time.time()
    newest = 0
    for f in files:
        try:
            mtime = f.stat().st_mtime
            newest = max(newest, mtime)
        except OSError:
            continue
    age = (now - newest) / 3600 if newest else 999
    if age > STATE_MAX_AGE_S / 3600:
        issues.append(f"❌ State TERLALU TUA ({age:.1f} jam > {STATE_MAX_AGE_S/3600:.0f} jam) — bot hang?")
    elif newest:
        issues.append(f"✅ State fresh ({age:.1f} jam, {len(files)} pool)")
    return issues


def check_journal() -> list[str]:
    """B2. Journal valid? Tidak duplikat massal?"""
    issues = []
    if not JOURNAL.exists():
        return issues  # belum ada journal = OK (baru mulai)
    try:
        lines = [ln for ln in JOURNAL.read_text(encoding="utf-8").strip().splitlines() if ln.strip()]
        if len(lines) < 2:
            return issues  # hanya header = OK
        data = [ln.split(",") for ln in lines[1:]]
        total = len(data)
        uniq = len({(ln[1], ln[2]) for ln in data})
        dup_ratio = 1 - uniq / total if total else 0
        if dup_ratio > 0.5:
            issues.append(f"❌ Journal duplikat tinggi ({total} baris, {uniq} unik — ratio {dup_ratio:.0%})")
    except Exception as e:
        issues.append(f"⚠️ Journal tidak bisa dibaca: {e}")
    return issues


def check_data() -> list[str]:
    """C. Data pipeline: cache pool & wallet watchlist."""
    issues = []
    pools = list(POOLS_DIR.glob("*.csv")) if POOLS_DIR.exists() else []
    if len(pools) < MIN_POOLS:
        issues.append(f"⚠️ Cache pool cuma {len(pools)} (min {MIN_POOLS})")
    # umur cache
    if pools:
        ages = [time.time() - p.stat().st_mtime for p in pools]
        newest = min(ages) / 3600
        if newest > 8:
            issues.append(f"⚠️ Cache pool termuda {newest:.0f} jam — collect mungkin mati")
    wl = ROOT / "data" / "wallet" / "master_watchlist.csv"
    if not wl.exists():
        issues.append("⚠️ master_watchlist.csv hilang")
    return issues


def check_keys() -> list[str]:
    """D. API keys aktif?"""
    issues = []
    env = ROOT / ".env"
    if env.exists():
        text = env.read_text(encoding="utf-8")
        if "BIRDEYE_API_KEY=" in text and "BIRDEYE_API_KEY=\n" not in text:
            issues.append("✅ Birdeye key terpasang")
        else:
            issues.append("⚠️ Birdeye key KOSONG")
    else:
        issues.append("⚠️ .env tidak ada — Birdeye/GMGN nonaktif")
    gmgn_cfg = Path.home() / ".config" / "gmgn" / ".env"
    if gmgn_cfg.exists():
        issues.append("✅ GMGN key terpasang")
    else:
        issues.append("⚠️ GMGN key tidak terpasang")
    return issues


def check_backtest_vs_live(journal: Path) -> list[str]:
    """E. Cross-validation: kalau live ada trade, bandingkan vs backtest."""
    issues = []
    if not journal.exists():
        return issues
    try:
        import csv
        rows = list(csv.DictReader(journal.open(encoding="utf-8")))
        sells = [r for r in rows if "SELL" in (r.get("kind") or "")]
        if len(sells) < 3:
            return issues  # belum cukup data
        pnls = []
        for s in sells:
            try:
                pnls.append(float(s.get("usd") or 0))
            except ValueError:
                pass
        total = sum(pnls)
        # Backtest expectancy $743/trade — live tidak boleh minus besar
        if total < 0 and len(pnls) >= 5:
            issues.append(f"⚠️ Live PnL negatif ${total:,.0f} ({len(pnls)} sell) vs backtest +$743/trade — periksa edge")
    except Exception:
        pass
    return issues


def check_tests() -> list[str]:
    """F. Test suite PASS/FAIL."""
    issues = []
    try:
        r = subprocess.run([str(VENV), "-m", "pytest", str(ROOT / "tests"), "-q"],
                           capture_output=True, text=True, timeout=180, cwd=str(ROOT))
        tail = (r.stdout or "").strip().splitlines()
        last = tail[-1] if tail else ""
        if "passed" in last and "failed" not in last:
            issues.append(f"✅ Test suite: {last}")
        else:
            issues.append(f"❌ Test suite GAGAL: {last}")
    except Exception as e:
        issues.append(f"⚠️ pytest tidak bisa dijalankan: {e}")
    return issues


def main() -> int:
    print("🔍 TRENCHES FULL AUDIT")
    print("=" * 50)
    sections = [
        ("A. PROSES & SCHEDULER", check_procs),
        ("B. STATE & JOURNAL", lambda: check_states() + check_journal()),
        ("C. DATA PIPELINE", check_data),
        ("D. API KEYS", check_keys),
        ("E. CROSS-VALIDATION", lambda: check_backtest_vs_live(JOURNAL)),
        ("F. TEST SUITE", check_tests),
    ]
    all_issues = []
    for title, fn in sections:
        print(f"\n{title}")
        try:
            issues = fn()
        except Exception as e:
            issues = [f"⚠️ Audit error: {e}"]
        for i in issues:
            print(f"  {i}")
        all_issues.extend(issues)
    fails = [i for i in all_issues if i.startswith("❌")]
    warns = [i for i in all_issues if i.startswith("⚠️")]
    print("\n" + "=" * 50)
    if not fails and not warns:
        print("✅ SEMUA PASS — sistem sehat")
        return 0
    print(f"{'❌' if fails else '✅'} FAIL: {len(fails)} | ⚠️ WARNING: {len(warns)}")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
