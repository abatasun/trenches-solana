"""Trenches Playbook Bot — CLI.

Subcommand:
  replay   — jalankan state machine atas fixture sintetis
  fetch    — ambil trending pools Solana dari GeckoTerminal (read-only)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from trenches.config import TrenchesConfig
from trenches.machine import MarketSnapshot, EventKind
from trenches.backtest import replay, format_replay
from trenches.data import gecko_trending_pools, DataSourceError


# ── fixture sintetis: pump -> retrace -> absorption -> reclaim -> TP ──
def synthetic_pump_reclaim_fixture() -> list[MarketSnapshot]:
    """Fixture deterministik setup Post-Pump Reclaim.

    Baseline $1.00 -> pump 2x -> retrace -35% -> absorb 6 bars -> reclaim -> TP1/TP2/TP3.
    """
    snapshots: list[MarketSnapshot] = []
    ts = 1_700_000_000.0
    step = 300.0  # 5 menit per poll

    def snap(price: float, vol: float, liq: float = 50_000) -> MarketSnapshot:
        nonlocal ts
        s = MarketSnapshot(ts=ts, price_usd=price, volume_usd=vol, liquidity_usd=liq)
        ts += step
        return s

    # phase 1: qualify + pump (baseline 1.00 -> 2.10)
    for i, p in enumerate([1.00, 1.10, 1.35, 1.70, 2.10]):
        snapshots.append(snap(p, 8_000 if i < 3 else 30_000))

    # phase 2: retrace (2.10 -> 1.36, -35%)
    snapshots.append(snap(1.85, 25_000))
    snapshots.append(snap(1.60, 18_000))
    snapshots.append(snap(1.42, 12_000))
    snapshots.append(snap(1.36, 9_000))

    # phase 3: absorption (no new low, volume kontrak) — 8 bars
    for p in [1.38, 1.37, 1.39, 1.38, 1.40, 1.41, 1.39, 1.40]:
        snapshots.append(snap(p, 5_000))

    # phase 4: reclaim -> entry 1 (volume REBOUND, 3 bars konfirmasi)
    snapshots.append(snap(1.60, 11_000))
    snapshots.append(snap(1.55, 11_500))
    snapshots.append(snap(1.62, 12_000))

    # entry 2: retest + bounce
    snapshots.append(snap(1.58, 6_000))
    snapshots.append(snap(1.63, 7_000))

    # entry 3: new high di atas peak (2.10)
    snapshots.append(snap(2.15, 15_000))
    snapshots.append(snap(2.30, 20_000))

    # TP1 (+40% dari avg entry ~1.80): 2.52 — tercapai di 2.80
    # TP2 (+80%): 3.24
    snapshots.append(snap(2.80, 25_000))
    snapshots.append(snap(3.30, 28_000))
    # TP3 (+150%): 4.50
    snapshots.append(snap(4.60, 32_000))
    return snapshots


def synthetic_death_fixture() -> list[MarketSnapshot]:
    """Fixture death spiral: pump -> dump terus -> gak pernah reclaim."""
    snapshots: list[MarketSnapshot] = []
    ts = 1_700_000_000.0
    step = 300.0

    def snap(price: float, vol: float, liq: float = 50_000) -> MarketSnapshot:
        nonlocal ts
        s = MarketSnapshot(ts=ts, price_usd=price, volume_usd=vol, liquidity_usd=liq)
        ts += step
        return s

    # pump dengan volume ekspansi
    for p, v in [(1.00, 20_000), (1.20, 22_000), (1.60, 45_000), (2.00, 50_000)]:
        snapshots.append(snap(p, v))
    # dump terus-menerus, volume turun, gak pernah reclaim
    for p, v in [(1.80, 15_000), (1.50, 12_000), (1.20, 9_000), (0.90, 7_000), (0.60, 6_000), (0.40, 5_000)]:
        snapshots.append(snap(p, v))
    return snapshots


def cmd_replay(args: argparse.Namespace) -> int:
    cfg = TrenchesConfig.from_settings(capital_usd=args.capital)
    if args.fixture == "pump_reclaim":
        snaps = synthetic_pump_reclaim_fixture()
    elif args.fixture == "death":
        snaps = synthetic_death_fixture()
    else:
        print(f"fixture tidak dikenal: {args.fixture}", file=sys.stderr)
        return 2

    res = replay("FIXTURE", snaps, cfg)
    print(format_replay(res))
    return 0


def cmd_fetch(args: argparse.Namespace) -> int:
    cfg = TrenchesConfig()
    try:
        pools = gecko_trending_pools(cfg, limit=args.limit)
    except DataSourceError as e:
        print(f"FAIL fetch: {e}", file=sys.stderr)
        return 1
    print(f"OK — {len(pools)} trending pools (read-only, tidak ada trade):")
    for i, p in enumerate(pools[:10], 1):
        print(f"  {i:2d}. ${p.price_usd:<12.6f} liq=${p.liquidity_usd:>12,.0f} vol24h=${p.volume_usd:>14,.0f}")
    return 0


def cmd_backtest_csv(args: argparse.Namespace) -> int:
    """Replay machine atas data OHLCV yang sudah dikumpulkan (data/pools/*.csv)."""
    from trenches.candlefeed import load_ohlcv_csv

    cfg = TrenchesConfig.from_settings(capital_usd=args.capital)
    if args.min_liquidity is not None:
        cfg = TrenchesConfig.from_settings(capital_usd=args.capital, min_liquidity_usd=args.min_liquidity)

    if args.csv:
        paths = [Path(args.csv)]
    else:
        data_dir = Path(__file__).resolve().parent.parent / "data" / "pools"
        paths = sorted(data_dir.glob("*.csv")) if data_dir.exists() else []
    if not paths:
        print("Tidak ada data — jalankan `tools/collect.py` dulu.", file=sys.stderr)
        return 1

    print(f"Replay {len(paths)} pool (min_liquidity={cfg.min_liquidity_usd:,.0f}):")
    print(f"  {'pool':<16} {'state':<10} {'buys':<5} {'sells':<6} {'realized_pnl':<12} {'fees':<10}")
    total_pnl = 0.0
    total_fees = 0.0
    trades = 0
    for path in paths:
        snaps = load_ohlcv_csv(path)
        if not snaps:
            continue
        res = replay(path.stem, snaps, cfg)
        p = res.paper
        buys = sum(1 for e in res.events if e.kind == EventKind.BUY_TRANCHE)
        sells = sum(1 for e in res.events if e.kind not in (EventKind.NOTE, EventKind.BUY_TRANCHE))
        total_pnl += p["realized_pnl_usd"]
        total_fees += p["total_fees_usd"]
        trades += p["trade_count"]
        print(f"  {path.stem[:14]:<16} {res.final_state:<10} {buys:<5} {sells:<6} "
              f"${p['realized_pnl_usd']:<10.2f} ${p['total_fees_usd']:<8.2f}")
    print("-" * 60)
    print(f"  TOTAL: {len(paths)} pool | {trades} trade | pnl ${total_pnl:.2f} | fees ${total_fees:.2f}")
    print("  ⚠️  Survivorship bias: hanya pool yang masih terindeks. Bukan sampel acak.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="trenches-cli", description="Trenches Playbook Bot (paper only)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_replay = sub.add_parser("replay", help="replay fixture sintetis")
    p_replay.add_argument("--fixture", default="pump_reclaim", choices=["pump_reclaim", "death"])
    p_replay.add_argument("--capital", type=float, default=1_000.0)
    p_replay.set_defaults(func=cmd_replay)

    p_fetch = sub.add_parser("fetch", help="ambil trending pools Solana (read-only)")
    p_fetch.add_argument("--limit", type=int, default=10)
    p_fetch.set_defaults(func=cmd_fetch)

    p_bk = sub.add_parser("backtest-csv", help="replay machine atas data/pools/*.csv")
    p_bk.add_argument("--csv", default=None, help="satu file CSV spesifik")
    p_bk.add_argument("--capital", type=float, default=1_000.0)
    p_bk.add_argument("--min-liquidity", type=float, default=None,
                      help="override min_liquidity (0 = nonaktifkan gate, lihat candlefeed)")
    p_bk.set_defaults(func=cmd_backtest_csv)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())