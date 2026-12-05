"""Replay engine — backtest / simulasi state machine atas fixture data.

Tidak ada look-ahead: machine hanya melihat snapshot yang sudah masuk.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .config import TrenchesConfig
from .machine import PostPumpReclaimMachine, MarketSnapshot, Event, EventKind
from .paper import PaperExecutor, CostModel


@dataclass
class ReplayResult:
    token: str
    final_state: str
    transitions: list[str] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    paper: dict = field(default_factory=dict)


def replay(token: str, snapshots: list[MarketSnapshot], cfg: TrenchesConfig,
           cost: CostModel | None = None) -> ReplayResult:
    """Replay deretan snapshot ke machine + paper executor."""
    machine = PostPumpReclaimMachine(token, cfg)
    execr = PaperExecutor(cfg, cost)
    events_all: list[Event] = []

    for snap in snapshots:
        events = machine.step(snap)
        for ev in events:
            if ev.kind != EventKind.NOTE:
                execr.apply(token, ev)
            events_all.append(ev)

    # nilai posisi tersisa di harga snapshot terakhir (jika masih aktif)
    last_price = snapshots[-1].price_usd if snapshots else 0.0
    return ReplayResult(
        token=token,
        final_state=machine.state.name,
        transitions=machine.metrics.transitions,
        events=events_all,
        paper=execr.summary(last_price),
    )


def format_replay(res: ReplayResult) -> str:
    lines = [f"TOKEN {res.token} -> {res.final_state}"]
    for t in res.transitions:
        lines.append(f"  {t}")
    for ev in res.events:
        if ev.kind != EventKind.NOTE:
            lines.append(f"  [{ev.kind.name}] {ev.msg}")
    lines.append(f"  PAPER: {res.paper}")
    return "\n".join(lines)