"""Sensitivity sweep — parameter mana yang paling load-bearing.

Cara kerja:
1. Baseline: replay semua skenario dengan config default -> outcome signature.
2. Untuk tiap parameter: variasikan (naik/turun), replay ulang, bandingkan signature.
3. FLIP = outcome berubah vs baseline. Parameter dengan flip terbanyak = paling sensitif.

Outcome signature: (final_state, n_buys, n_sells, realized_pnl>0)
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from trenches.config import TrenchesConfig
from trenches.backtest import replay
from trenches.scenarios import SCENARIOS
from trenches.machine import EventKind


@dataclass(frozen=True)
class Outcome:
    final_state: str
    n_buys: int
    n_sells: int
    pnl_positive: bool


def outcome_for(scenario: list, cfg: TrenchesConfig) -> Outcome:
    res = replay("S", scenario, cfg)
    buys = sum(1 for e in res.events if e.kind == EventKind.BUY_TRANCHE)
    sells = sum(1 for e in res.events if e.kind not in (EventKind.NOTE, EventKind.BUY_TRANCHE))
    return Outcome(res.final_state, buys, sells, res.paper["realized_pnl_usd"] > 0)


# parameter sweep grid: (nama, default, list variasi)
# variasi dibuat relatif thd default, di-clamp ke domain valid
INT_FIELDS = {"absorb_bars", "reclaim_confirm_bars", "dead_volume_bars", "max_holding_polls",
              "dist_reject_bars", "min_checklist_score"}


def variations(name: str, default):
    if name in INT_FIELDS:
        return {f"-{n}": max(1, int(default) - n) for n in (1, 2)} | \
               {f"+{n}": int(default) + n for n in (1, 2)}
    return {
        "-50%": max(0.01, default * 0.5),
        "-25%": max(0.01, default * 0.75),
        "+25%": default * 1.25,
        "+50%": default * 1.5,
    }


def main() -> int:
    base_cfg = TrenchesConfig()
    base_outcomes = {name: outcome_for(series, base_cfg) for name, series in SCENARIOS.items()}

    print("BASELINE (default config):")
    print(f"  {'skenario':<20} {'state':<10} {'buys':<5} {'sells':<6} {'pnl>0':<6}")
    for name, o in base_outcomes.items():
        print(f"  {name:<20} {o.final_state:<10} {o.n_buys:<5} {o.n_sells:<6} {str(o.pnl_positive):<6}")

    params = [f.name for f in __import__("dataclasses").fields(TrenchesConfig)]
    # lewati field non-threshold (api base url, capital, dll) — fokus behavioral
    skip = {"capital_usd", "geckoterminal_base", "birdeye_base", "poll_interval_s",
            "min_holders", "min_token_age_s", "dead_liquidity_usd", "min_liquidity_usd",
            "min_volume_usd", "fee_bps", "slippage_bps", "gas_usd", "tp1_close_frac",
            "tp2_close_frac", "alloc_frac", "entry3_new_high", "max_token_age_s"}
    params = [p for p in params if p not in skip]

    print("\nSENSITIVITY (flip count per parameter, max 6 skenario):")
    results = []
    for pname in params:
        default = getattr(base_cfg, pname)
        flips = 0
        for label, val in variations(pname, default).items():
            if val <= 0:
                continue
            cfg = TrenchesConfig.from_settings(**{pname: val})
            for name, series in SCENARIOS.items():
                o = outcome_for(series, cfg)
                if o != base_outcomes[name]:
                    flips += 1
        results.append((flips, pname))

    results.sort(reverse=True)
    print(f"  {'flips':<6} {'parameter':<28} {'default':<10}")
    for flips, pname in results:
        print(f"  {flips:<6} {pname:<28} {getattr(base_cfg, pname)!s:<10}")

    print("\nINTERPRETASI:")
    for flips, pname in results:
        level = "SANGAT SENSITIF" if flips >= 6 else "SENSITIF" if flips >= 3 else "moderat" if flips >= 1 else "stabil"
        print(f"  {pname:<28} -> {level} ({flips} flip)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
