"""TRENCHES SELF-HEAL — audit cepat + restart otomatis kalau bot mati.

Dijalankan tiap 30 menit. Kalau state terlalu tua / proses mati,
restart task TrenchesLivePaper otomatis, lalu lapor ke chat.
"""
import subprocess
import sys
import time
from pathlib import Path

STATE_DIR = Path(r"C:\Users\akunp\.cursor\projects\empty-window\trenches-playbook-bot\logs\live_state")
STATE_MAX_AGE_S = 3600 * 3  # 3 jam


def state_age_hours() -> float | None:
    if not STATE_DIR.exists():
        return None
    files = list(STATE_DIR.glob("*.json"))
    if not files:
        return None
    newest = max(f.stat().st_mtime for f in files)
    return (time.time() - newest) / 3600


def is_proc_running() -> bool:
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq python.exe"],
                           capture_output=True, text=True, timeout=15)
        return "python.exe" in r.stdout
    except Exception:
        return False


def restart():
    subprocess.run(["schtasks", "/run", "/tn", "TrenchesLivePaper"],
                   capture_output=True, text=True, timeout=30)


def main() -> int:
    age = state_age_hours()
    proc = is_proc_running()

    # Kalau tidak ada state sama sekali & tidak ada proses -> kemungkinan belum mulai
    if age is None and not proc:
        # coba start
        restart()
        print("🔄 TrenchesLivePaper belum jalan — mencoba start.")
        return 0

    if age is not None and age > STATE_MAX_AGE_S / 3600:
        restart()
        print(f"🚨 STATE STALE {age:.1f} jam (>3h) — bot di-restart otomatis.")
        return 0

    if age is None:
        print("🤖 Bot hidup (proses jalan), state belum ada.")
        return 0

    # Sehat — diam (jangan spam)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
