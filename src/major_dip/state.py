"""Major Dip state + journal."""
from __future__ import annotations

import csv
import json
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
STATE_PATH = ROOT / "logs" / "major_dip_state.json"
JOURNAL_PATH = ROOT / "logs" / "major_dip_journal.csv"


@dataclass
class MDPosition:
    token: str
    symbol: str
    usd_in: float = 0.0
    entry_price: float = 0.0
    entry_ts: float = 0.0
    peak_after_entry: float = 0.0


@dataclass
class MDState:
    capital_usdc: float = 1_000.0
    position: MDPosition | None = None
    peak_equity_usd: float = 1_000.0
    started_ts: float = field(default_factory=time.time)
    updated_ts: float = field(default_factory=time.time)
    trade_count: int = 0
    wins: int = 0
    realized_pnl_usd: float = 0.0

    def to_dict(self) -> dict:
        d = asdict(self)
        d["position"] = asdict(self.position) if self.position else None
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "MDState":
        pos = d.get("position")
        return cls(
            capital_usdc=d.get("capital_usdc", 1_000.0),
            position=MDPosition(**pos) if pos else None,
            peak_equity_usd=d.get("peak_equity_usd", 1_000.0),
            started_ts=d.get("started_ts", time.time()),
            updated_ts=d.get("updated_ts", time.time()),
            trade_count=d.get("trade_count", 0),
            wins=d.get("wins", 0),
            realized_pnl_usd=d.get("realized_pnl_usd", 0.0),
        )


def load_state() -> MDState:
    if STATE_PATH.exists():
        try:
            return MDState.from_dict(json.loads(STATE_PATH.read_text(encoding="utf-8")))
        except Exception:
            pass
    return MDState()


def save_state(state: MDState) -> None:
    state.updated_ts = time.time()
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state.to_dict(), indent=1), encoding="utf-8")
    STATE_PATH.replace(tmp)


def init_journal() -> None:
    if not JOURNAL_PATH.exists():
        JOURNAL_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(JOURNAL_PATH, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(["ts", "kind", "token", "price", "usd", "equity",
                                    "trade_count", "wins", "realized", "msg"])


def journal(row: dict) -> None:
    init_journal()
    with open(JOURNAL_PATH, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([f"{row.get('ts', time.time()):.0f}", row.get("kind", ""),
                                row.get("token", ""), row.get("price", 0),
                                f"{row.get('usd', 0):.2f}", f"{row.get('equity', 0):.2f}",
                                row.get("trade_count", 0), row.get("wins", 0),
                                f"{row.get('realized', 0):.2f}", row.get("msg", "")[:80]])
