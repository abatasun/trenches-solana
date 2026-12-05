"""LP Yield CLI: run / status."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import LPConfig
from .state import load_state, JOURNAL_PATH
from . import math_tools as m


def cmd_status() -> int:
    cfg = LPConfig()
    state = load_state()
    print(f"LP Yield Bot — {cfg.pool_label} ({cfg.network})")
    print(f"  capital config : ${cfg.capital_usd:,.0f}")
    if state.position.usdc_in <= 0 and state.capital_usdc >= cfg.capital_usd:
        print("  status         : belum deposit (menunggu run pertama)")
        return 0
    print(f"  posisi         : ${state.position.usdc_in:,.2f} @ entry {state.position.entry_price_net_usd:.6f}")
    print(f"  capital sisa   : ${state.capital_usdc:,.2f}")
    print(f"  fee accured    : ${state.fee_accrued_usd:,.2f}")
    print(f"  IL accrued     : ${state.il_accrued_usd:,.2f}")
    print(f"  rebalances     : {state.rebalance_count}")
    print(f"  peak equity    : ${state.peak_equity_usd:,.2f}")
    print(f"  journal        : {JOURNAL_PATH}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="lp_yield")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="jalankan poll loop (6h)")
    sub.add_parser("status", help="status posisi")
    args = p.parse_args(argv)
    if args.cmd == "run":
        from .runner import run_forever
        return run_forever()
    return cmd_status()


if __name__ == "__main__":
    raise SystemExit(main())
