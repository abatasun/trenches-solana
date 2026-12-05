"""Cross-check wallet verified + bobot profil perilaku (wallet intelligence).

Cek apakah wallet verified (fomoscan) ada di top holders token. Setiap
match diberi BOBOT berdasarkan profil perilaku wallet (dari
behavior_analysis.csv):

  KONSISTEN (WR>=50%)  -> bobot 3 (signal kuat)
  SELEKTIF             -> bobot 2
  AGRESIF/MOONSHOT     -> bobot 1
  (tanpa data)         -> bobot 1

Semakin tinggi skor, semakin kuat co-occurrence signal (konsep mage):
beberapa smart wallet KONSISTEN di token yang sama = sinyal berkualitas.
"""
from __future__ import annotations

import csv
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from trenches.config import TrenchesConfig
from trenches.data import birdeye_token_holders, DataSourceError, RateLimitError

WATCHLIST = ROOT / "data" / "wallet" / "master_watchlist_verified.csv"
BEHAVIOR = ROOT / "data" / "wallet" / "behavior_analysis.csv"
TOPHOLDER_LIMIT = 50

# bobot profil perilaku
PROFILE_WEIGHT = {
    "KONSISTEN": 3,
    "SELEKTIF": 2,
    "AGRESIF": 1,
    "MOONSHOT": 1,
}


def load_wallets_with_weight() -> dict[str, dict]:
    """Map address -> {name, weight, profile} dari watchlist verified + behavior."""
    # baca behavior profile per handle
    prof = {}
    if BEHAVIOR.exists():
        with open(BEHAVIOR, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                h = (r.get("handle") or "").strip().lower()
                if h:
                    prof[h] = r.get("profile", "")
    out = {}
    if WATCHLIST.exists():
        with open(WATCHLIST, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                addr = (r.get("solana_address") or "").strip()
                if not addr:
                    continue
                handle = (r.get("handle") or "").strip()
                p = prof.get(handle.lower(), "")
                weight = 1
                for key, w in PROFILE_WEIGHT.items():
                    if key in p:
                        weight = w
                        break
                out[addr.lower()] = {"name": handle or addr[:8], "weight": weight, "profile": p}
    return out


def cross_check_token(cfg: TrenchesConfig, token_address: str,
                      wallets: dict[str, dict] | None = None) -> list[dict]:
    """Cek wallet verified di top holders token, dengan bobot profil.

    Returns list of {wallet, name, amount_usd, weight, profile}. Kosong = no match.
    """
    if wallets is None:
        wallets = load_wallets_with_weight()
    if not wallets:
        return []
    try:
        holders = birdeye_token_holders(cfg, token_address, limit=TOPHOLDER_LIMIT)
    except (DataSourceError, RateLimitError):
        return []
    matches = []
    for h in holders:
        addr = (h.get("address") or "").lower()
        if addr in wallets:
            w = wallets[addr]
            matches.append({
                "wallet": addr,
                "name": w["name"],
                "amount_usd": h.get("amount_usd", 0),
                "weight": w["weight"],
                "profile": w["profile"],
            })
    return matches


def cross_check_score(matches: list[dict]) -> dict:
    """Hitung skor co-occurrence berbobot dari matches."""
    if not matches:
        return {"n": 0, "weighted": 0, "consistent": 0}
    n = len(matches)
    weighted = sum(m["weight"] for m in matches)
    consistent = sum(1 for m in matches if m["weight"] >= 3)
    return {"n": n, "weighted": weighted, "consistent": consistent}


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Cross-check token vs wallet verified (berbobot)")
    parser.add_argument("--token", required=True, help="token address (mint)")
    args = parser.parse_args()

    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")

    cfg = TrenchesConfig()
    wallets = load_wallets_with_weight()
    print(f"Wallet verified: {len(wallets)} address (dgn bobot profil)")
    time.sleep(1)
    matches = cross_check_token(cfg, args.token, wallets)
    score = cross_check_score(matches)
    if matches:
        print(f"\n✅ {score['n']} wallet verified hold token ini | "
              f"weighted={score['weighted']} | consistent={score['consistent']}")
        for m in sorted(matches, key=lambda x: -x["weight"]):
            prof = m["profile"].split("|")[-1].strip() if m["profile"] else "?"
            print(f"  {m['name']:<16} ${m['amount_usd']:>12,.0f}  "
                  f"[weight {m['weight']}] {prof}")
    else:
        print("\n❌ Tidak ada wallet verified di top holders token ini.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
