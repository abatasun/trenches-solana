"""Multi-Clan Wallet Watchlist + Aggregator (FOMO).

Menggabungkan anggota semua clan FOMO top (Grand, Ender, Dabal,
Conviction Capital), cross-reference address on-chain dari
fomo_leaderboard.csv, lalu buat master watchlist unik (dedupe by address).

Output:
  data/wallet/clans/         — per-clan watchlist
  data/wallet/master_watchlist.csv — semua wallet unik dari semua clan
"""
from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOMO_CSV = ROOT / "data" / "wallet" / "fomo_leaderboard.csv"
CLANS_DIR = ROOT / "data" / "wallet" / "clans"
MASTER = ROOT / "data" / "wallet" / "master_watchlist.csv"

# Data clan — (clan_name, founder, [(display, handle_x, pnl_24h), ...])
# handle_x dipakai utk cross-reference ke FOMO CSV (kolom twitter)
CLANS = {
    "Grand": {
        "founder": "Quanterty",
        "members": [
            ("Qwerty", "Quanterty", 387942), ("Dxrant", "Dxranteth", 118831),
            ("insentos", "inse", 82092), ("Eric", "ericceth", 53892),
            ("Chun Doo-hwan", "ChunDoohwann", 52598), ("69", "luver", 36888),
            ("444", "fourfourfour", 21800), ("Ew4rdo", "Ew4rdo", 21000),
            ("devv", "devwyd", 19100), ("onchain", "guard", 4000),
            ("Crustball", "crustball", 1800), ("mostache", "mostxche", 1600),
            ("Forgivable", "0xForgivable", 1300), ("Mike", "test", 80),
            ("Wutang", "wutangx0", None), ("Woz", "wozsol", None),
            ("Swarm", "swarmxbt", None), ("Grinder", "Grinder", -2200),
            ("zzzzzzzzzzz", "zzzzzzzzz", -6000), ("Valopa", "buyer", -19000),
        ],
    },
    "Ender": {
        "founder": "change",
        "members": [
            ("change", "change", 332100), ("quaker", "quakerrz", 24100),
            ("vinny", "vinnysos", 19900), ("Ayovex🦕", "VexRex23", 14500),
            ("yewmp", "yewmp", 12300), ("opus", "opusmagnum", 11200),
            ("bhaws", "godismysav1or", 6200), ("nfd", "nfd", 4600),
            ("DeGenEstro", "Pastrami_A", -69), ("heyduds", "heyduds8", -171),
            ("ComeUpKhan", "ComeUpKhan", -554),
        ],
    },
    "Dabal": {
        "founder": "dylansdegens",
        "members": [
            ("Vee", "theveeman", 303100), ("Visionary", "Visi235", 129700),
            ("joji", "metaversejoji", 35300), ("Miyamoto", "iruletrenches", 33600),
            ("RUNE", "RuneCrypto_", 28600), ("lyxe", "cryptolyxe", 27500),
            ("Alexandar", "Alexandar", 26500), ("KP", "KPsConviction", 20800),
            ("staticc", "staticc", 19500), ("Rach", "RachelWolchin", 9800),
            ("DOGE OG", "DogeSpaceXX", 9500), ("jones rida👺", "jonesrida", 8400),
            ("Sassy", "SassyTheSasquatch_", 4400), ("Rafael", "rafael_on_chain", 265),
            ("Genetic", "Genetic", 116), ("Wulf 🐺", "wulfcryptox", None),
            ("cheatcoiner.eth", "cheatcoiner", None), ("Soul", "MrSoulToken", -2200),
            ("eye zen hour 🥶", "eyezenhour", -3100), ("NDF", "NDFSmurf", -4600),
            ("Bogdan", "SaintBogdan", -5000), ("Chrollo", "ChrolloLucifer", -5400),
            ("Pika XBT", "XbtPika", -10700), ("Aliaian 龙🔸🐉", "Aliaian", -18100),
            ("Dylan.Eth", "dylansdegens", -33600),
        ],
    },
    "Conviction Capital": {
        "founder": "patrickb0x",
        "members": [
            ("Unipcs", "unipcs", 267200), ("PoorGoat🐂🀄️💛🐈", "PoorGoat_", 165300),
            ("Crissy", "sadcrissy", 62100), ("Bull.Path 🫵😹", "Bull_Path", 49500),
            ("Logan Lim", "loganlim_x", 26200), ("Chizx", "ImChizx", 24300),
            ("Σ", "Trenchwarior", 16900), ("HPD", "harrypauldavies", 13800),
            ("Rebel with snacks", "rebelwithsnacks", 8800), ("Meme", "MemeCooksx", 5600),
            ("PRODIGY", "kingprodi", 4700), ("MrMetavers3", "MrMetavers3", 1700),
            ("navi", "navi9000x", 1000), ("casper", "caspereux", 296),
            ("31337", "31337___", None), ("Clark 🆓", "Clark10x", -633),
            ("Blunt", "BluntCap", -1100), ("Steve👽", "SteveBeyondX", -1300),
            ("Dan", "dancrypto", -1900), ("Ash", "AshxMeta", -2300),
            ("penguin", "letsgopenguin", -2600), ("gav", "solgavvv", -3000),
            ("Cryo Palmar", "CryoPalmar", -3000), ("Patrick", "patrickb0x", -4400),
            ("aboc", "1aboc", -5400), ("Burry", "EarlyBurry", -7500),
            ("Jack", "boosteryting", -35900),
        ],
    },
}


def load_fomo() -> dict:
    """Map handle -> row dari FOMO CSV."""
    if not FOMO_CSV.exists():
        return {}
    with open(FOMO_CSV, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    by_handle = {}
    for r in rows:
        x = (r.get("twitter") or "").split("/")[-1].strip().lower()
        by_handle[x] = r
    return by_handle


def main() -> int:
    fomo = load_fomo()
    CLANS_DIR.mkdir(parents=True, exist_ok=True)

    master = {}  # address -> {name, handle_x, clans:set, pnl_all, trades, volume}
    for clan, data in CLANS.items():
        rows = []
        for name, hx, pnl24 in data["members"]:
            row = fomo.get(hx.strip().lower())
            addr = (row.get("address") or "").strip() if row else ""
            rows.append([name, hx, addr, f"{pnl24:.0f}" if pnl24 is not None else ""])
            if addr:
                al = addr.lower()
                if al not in master:
                    master[al] = {"name": name, "handle": hx,
                                  "pnl": row.get("pnl", ""), "trades": row.get("numTrades", ""),
                                  "vol": row.get("totalVolume", ""), "clans": set()}
                master[al]["clans"].add(clan)
                # prefer name dari clan dgn pnl 24h tertinggi? keep first
        # simpan per-clan
        with open(CLANS_DIR / f"{clan.lower().replace(' ','_')}.csv", "w",
                  newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["name", "handle_x", "address", "pnl_24h"])
            for r in sorted(rows, key=lambda x: -float(x[3]) if x[3] else 0):
                w.writerow(r)

    # master watchlist (dedupe by address)
    with open(MASTER, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["name", "handle_x", "address", "clans", "pnl_all", "trades", "volume"])
        for addr, m in sorted(master.items(), key=lambda x: -float(x[1]["pnl"] or 0)):
            w.writerow([m["name"], m["handle"], addr, "+".join(sorted(m["clans"])),
                        m["pnl"], m["trades"], m["vol"]])

    n_total = sum(len(c["members"]) for c in CLANS.values())
    n_unique = len(master)
    print(f"Clan: {len(CLANS)} | total anggota (dgn duplikat): {n_total}")
    print(f"Wallet UNIK (dedupe by address): {n_unique}")
    for clan, data in CLANS.items():
        with_addr = sum(1 for _, hx, _ in data["members"]
                        if (fomo.get(hx.lower()) or {}).get("address"))
        print(f"  {clan:<22} {len(data['members'])} anggota, {with_addr} punya address")
    print(f"\nPer-clan: {CLANS_DIR}/")
    print(f"Master unik: {MASTER}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
