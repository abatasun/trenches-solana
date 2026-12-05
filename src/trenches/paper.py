"""Paper executor — eksekusi simulasi + journal.

Murni offline. Tidak ada order sungguhan. CostModel terpisah dari machine
supaya machine tetap pure (data & eksekusi terisolasi).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .config import TrenchesConfig
from .machine import Event, EventKind


@dataclass
class CostModel:
    """Fee + slippage + gas per swap (dolar)."""
    fee_bps: float = 25.0
    slippage_bps: float = 150.0
    gas_usd: float = 0.02

    def buy_units(self, usd: float, price: float) -> tuple[float, float]:
        """Mengembalikan (units, cost_usd). Units = setelah fee+slippage."""
        fee = usd * self.fee_bps / 10_000
        slip = usd * self.slippage_bps / 10_000
        net = usd - fee - slip - self.gas_usd
        return net / price, usd

    def sell_usd(self, units: float, price: float) -> tuple[float, float]:
        """Mengembalikan (usd_bersih, usd_kotor)."""
        gross = units * price
        fee = gross * self.fee_bps / 10_000
        slip = gross * self.slippage_bps / 10_000
        return gross - fee - slip - self.gas_usd, gross


@dataclass
class PaperPosition:
    token: str
    cost_usd: float = 0.0
    units: float = 0.0
    avg_entry: float = 0.0
    entries: list[tuple[int, float, float]] = field(default_factory=list)  # (tranche, price, usd)

    def value_usd(self, price: float) -> float:
        return self.units * price


@dataclass
class JournalEntry:
    ts: float
    token: str
    kind: str
    price: float
    usd: float = 0.0
    units: float = 0.0
    note: str = ""


class PaperExecutor:
    """Mengeksekusi Event dari machine secara paper.

    - `capital`: saldo awal USD
    - `position`: posisi token yang sedang dibuka (satu per token)
    """

    def __init__(self, cfg: TrenchesConfig, cost: CostModel | None = None):
        self.cfg = cfg
        self.cost = cost or CostModel(fee_bps=cfg.fee_bps, slippage_bps=cfg.slippage_bps, gas_usd=cfg.gas_usd)
        self.capital: float = cfg.capital_usd
        self.positions: dict[str, PaperPosition] = {}
        self.journal: list[JournalEntry] = []
        self.trade_count: int = 0
        self.realized_pnl: float = 0.0
        self.total_fees_usd: float = 0.0

    # ── API ──

    def apply(self, token: str, event: Event) -> None:
        if event.kind == EventKind.BUY_TRANCHE:
            self._buy(token, event)
        elif event.kind in (EventKind.SELL_TP, EventKind.SELL_SL, EventKind.SELL_TIME, EventKind.SELL_FULL):
            self._sell(token, event)
        # NOTE: tidak aksi

    def equity(self, price: float) -> float:
        val = sum(p.value_usd(price) for p in self.positions.values())
        return self.capital + val

    # ── internal ──

    def _buy(self, token: str, event: Event) -> None:
        if token not in self.positions:
            self.positions[token] = PaperPosition(token=token)
        pos = self.positions[token]

        usd = self.cfg.capital_usd * event.close_frac
        if self.capital < usd:
            usd = self.capital
        if usd <= 0:
            return
        units, gross = self.cost.buy_units(usd, event.price_usd)
        pos.cost_usd += gross
        pos.units += units
        pos.entries.append((event.tranche, event.price_usd, gross))
        # avg entry dari total cost / total units (benar untuk akumulasi)
        pos.avg_entry = pos.cost_usd / pos.units if pos.units else 0
        self.capital -= gross
        self.trade_count += 1
        self.total_fees_usd += usd - units * event.price_usd  # fee + slippage + gas
        self.journal.append(JournalEntry(event.ts, token, "BUY", event.price_usd, gross, units, event.msg))

    def _sell(self, token: str, event: Event) -> None:
        pos = self.positions.get(token)
        if not pos or pos.units <= 0:
            return
        units_sell = pos.units * event.close_frac
        if event.close_frac >= 1.0:
            units_sell = pos.units
        usd_net, usd_gross = self.cost.sell_usd(units_sell, event.price_usd)

        # realized PnL (average cost basis invariant — aturan user)
        cost_basis = units_sell * pos.avg_entry
        pnl = usd_gross - cost_basis
        self.realized_pnl += pnl
        self.total_fees_usd += usd_gross - usd_net  # fee + slippage + gas (sudah termasuk di sell_usd)

        pos.units -= units_sell
        pos.cost_usd -= cost_basis
        self.capital += usd_net
        self.trade_count += 1
        self.journal.append(JournalEntry(event.ts, token, f"SELL:{event.kind.name}", event.price_usd, usd_net, units_sell, event.msg))

        if pos.units <= 1e-12:
            del self.positions[token]

    # ── laporan ──

    def summary(self, price: float) -> dict:
        return {
            "capital_usd": round(self.capital, 2),
            "positions_value_usd": round(sum(p.value_usd(price) for p in self.positions.values()), 2),
            "equity_usd": round(self.equity(price), 2),
            "realized_pnl_usd": round(self.realized_pnl, 2),
            "total_fees_usd": round(self.total_fees_usd, 2),
            "trade_count": self.trade_count,
            "open_positions": len(self.positions),
        }