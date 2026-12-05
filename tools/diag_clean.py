"""Bersihkan artefak tes di regime_exit_diag.csv (opsi A, 09/10).

File live TIDAK diubah. Output:
  logs/regime_exit_diag_clean.csv                 -> baris non-artefak
  logs/archive/regime_exit_diag_artefak_<ts>.csv  -> baris artefak (arsip)
Artefak = pos_price 0,001 (nilai fixture tes) DAN tanpa pool/liq.
Pakai: python tools/diag_clean.py [--dry]
"""
import csv
import sys
from datetime import datetime
from pathlib import Path

LOG = Path(r"D:\bots\trenches-playbook-bot\logs")
LIVE = LOG / "regime_exit_diag.csv"
DRY = "--dry" in sys.argv


def is_artefak(r: dict) -> bool:
    """Artefak fixture tes (terverifikasi 09/10 atas 35 baris):
    pos_price 0,001 + token dummy 0xaaaa../kosong + bar_src kosong.
    Baris LIVE yang kebetulan berharga 0,001 (pool/token/bar_src asli) tetap aman.
    """
    if (r.get("pos_price") or "").strip() != "0.001":
        return False
    tok = (r.get("token16") or "").strip().lower()
    if tok and tok != "0xaaaaaaaaaaaaaa":
        return False
    if (r.get("bar_src") or "").strip():
        return False
    return True


def main() -> None:
    rows = list(csv.DictReader(open(LIVE, encoding="utf-8-sig")))
    if not rows:
        print("kosong")
        return
    cols = list(rows[0].keys())
    art = [r for r in rows if is_artefak(r)]
    ok = [r for r in rows if not is_artefak(r)]
    print("kolom   :", ",".join(cols))
    print("total   :", len(rows), "| artefak:", len(art), "| bersih:", len(ok))
    n001 = sum(1 for r in rows if (r.get("pos_price") or "").strip() == "0.001")
    print("pos_price=0.001 murni:", n001, "(semua artefak?", n001 == len(art), ")")
    for r in art[:3]:
        print("  ART:", r.get("ts_wib"), r.get("kind"), r.get("token16"),
              r.get("sym"), (r.get("msg") or "")[:34].replace("\n", " "))
    for r in ok[:2]:
        print("  OK :", r.get("ts_wib"), r.get("kind"), r.get("token16"),
              r.get("sym"), (r.get("msg") or "")[:34].replace("\n", " "))
    if DRY:
        print("DRY — tidak menulis")
        return
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    (LOG / "archive").mkdir(exist_ok=True)
    ap = LOG / "archive" / f"regime_exit_diag_artefak_{ts}.csv"
    cp = LOG / "regime_exit_diag_clean.csv"
    with open(cp, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(ok)
    with open(ap, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(art)
    print("TULIS:", cp, "->", len(ok), "baris")
    print("ARSIP:", ap, "->", len(art), "baris")
    print("LIVE tak disentuh:", LIVE)


if __name__ == "__main__":
    main()