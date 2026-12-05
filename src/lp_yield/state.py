"""LP Yield Bot state + journal."""
from __future__ import annotations

import csv
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent  # repo root (bukan src/)
STATE_PATH = ROOT / "logs" / "lp_yield_state.json"
JOURNAL_PATH = ROOT / "logs" / "lp_yield_journal.csv"


@dataclass
class LPPosition:
    """Posisi LP saat ini (simulasi paper)."""
    usdc_in: float = 0.0            # total modal yang di-deposit
    token_net: float = 0.0          # unit token NET yang disetor
    token_usdg: float = 0.0         # unit USDG yang disetor
    entry_price_net_usd: float = 0.0  # harga NET saat deposit (USDG per NET)
    last_rebalance_ts: float = 0.0


@dataclass
class LPState:
    capital_usdc: float = 6_000.0
    position: LPPosition = field(default_factory=LPPosition)
    peak_equity_usd: float = 0.0
    started_ts: float = 0.0
    updated_ts: float = 0.0
    last_tick_ts: float = 0.0       # ts tick terakhir yang SELESAI diproses (guard anti double-tick)
    rebalance_count: int = 0
    fee_accrued_usd: float = 0.0
    il_accrued_usd: float = 0.0     # kumulatif IL mark-to-market (negatif = loss)
    migrate_streak: int = 0         # K35: scan berurutan dgn pool kompetitor unggul
    migrate_candidate: str = ""     # pair address kandidat terbaik saat ini

    def to_dict(self) -> dict:
        return {
            "capital_usdc": self.capital_usdc,
            "position": {
                "usdc_in": self.position.usdc_in,
                "token_net": self.position.token_net,
                "token_usdg": self.position.token_usdg,
                "entry_price_net_usd": self.position.entry_price_net_usd,
                "last_rebalance_ts": self.position.last_rebalance_ts,
            },
            "peak_equity_usd": self.peak_equity_usd,
            "started_ts": self.started_ts,
            "updated_ts": self.updated_ts,
            "last_tick_ts": self.last_tick_ts,
            "rebalance_count": self.rebalance_count,
            "migrate_streak": self.migrate_streak,
            "migrate_candidate": self.migrate_candidate,
            "fee_accrued_usd": self.fee_accrued_usd,
            "il_accrued_usd": self.il_accrued_usd,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "LPState":
        pos = d.get("position") or {}
        return cls(
            capital_usdc=float(d.get("capital_usdc", 6_000.0)),
            position=LPPosition(
                usdc_in=float(pos.get("usdc_in", 0.0)),
                token_net=float(pos.get("token_net", 0.0)),
                token_usdg=float(pos.get("token_usdg", 0.0)),
                entry_price_net_usd=float(pos.get("entry_price_net_usd", 0.0)),
                last_rebalance_ts=float(pos.get("last_rebalance_ts", 0.0)),
            ),
            peak_equity_usd=float(d.get("peak_equity_usd", 0.0)),
            started_ts=float(d.get("started_ts", 0.0)),
            updated_ts=float(d.get("updated_ts", 0.0)),
            last_tick_ts=float(d.get("last_tick_ts", 0.0)),
            rebalance_count=int(d.get("rebalance_count", 0)),
            migrate_streak=int(d.get("migrate_streak", 0)),
            migrate_candidate=str(d.get("migrate_candidate", "")),
            fee_accrued_usd=float(d.get("fee_accrued_usd", 0.0)),
            il_accrued_usd=float(d.get("il_accrued_usd", 0.0)),
        )


def load_state(path: Path = STATE_PATH) -> LPState:
    if not path.exists():
        return LPState()
    try:
        return LPState.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except Exception:
        return LPState()


def save_state(state: LPState, path: Path = STATE_PATH) -> None:
    state.updated_ts = time.time()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state.to_dict(), indent=2), encoding="utf-8")
    tmp.replace(path)


def init_journal(path: Path = JOURNAL_PATH) -> None:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(
                ["ts", "kind", "pool_price", "position_value", "capital",
                 "fee_period", "il_period", "equity", "hodl_equity", "pnl_vs_hodl", "msg"])


def journal(row: dict, path: Path = JOURNAL_PATH) -> None:
    with open(path, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([
            f"{row.get('ts', 0):.0f}", row.get("kind", ""), f"{row.get('pool_price', 0):.8f}",
            f"{row.get('position_value', 0):.2f}", f"{row.get('capital', 0):.2f}",
            f"{row.get('fee_period', 0):.2f}", f"{row.get('il_period', 0):.2f}",
            f"{row.get('equity', 0):.2f}", f"{row.get('hodl_equity', 0):.2f}",
            f"{row.get('pnl_vs_hodl', 0):.2f}", row.get("msg", "")])
