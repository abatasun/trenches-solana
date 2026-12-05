"""Major Dip machine — pure state machine (tanpa IO), testable.

States: WATCHING (scan) -> PUMPED (pump terdeteksi) -> RETRACING -> ENTRY
        -> EXITED (TP/SL/timeout) -> kembali WATCHING.
"""
from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass
class Bar:
    ts: float
    open: float
    high: float
    low: float
    close: float
    volume: float


class MajorDipMachine:
    def __init__(self, token: str, symbol: str, cfg):
        self.token = token
        self.symbol = symbol
        self.cfg = cfg
        self.state = "WATCHING"
        self._bars: list[Bar] = []
        self._baseline = 0.0
        self._peak = 0.0
        self._low_since = float("inf")
        self._absorb_streak = 0
        self._entry = None  # (price, ts, tp_px, sl_px, bars_held)

    def on_bar(self, bar: Bar) -> dict | None:
        """Proses 1 bar 4h. Return event dict atau None."""
        self._bars.append(bar)
        ev = None

        if self._entry is None:
            ev = self._scan_entry(bar)
        else:
            ev = self._manage_exit(bar)
        return ev

    # ---------- entry logic ----------
    def _scan_entry(self, bar: Bar) -> dict | None:
        cfg = self.cfg
        if self.state in ("PUMPED", "RETRACING"):
            self._update_trail(bar)
            return self._try_absorb(bar)

        # WATCHING: deteksi pump dari baseline 20 bar
        if len(self._bars) > cfg.baseline_bars:
            self._baseline = min(b.low for b in self._bars[-cfg.baseline_bars - 1:-1])
            if self._baseline > 0 and bar.close >= self._baseline * (1 + cfg.pump_pct / 100):
                self._transition("PUMPED", f"pump +{(bar.close/self._baseline-1)*100:.0f}%")
                self._peak = max(bar.high, bar.close)
                self._low_since = bar.low
        return None

    def _update_trail(self, bar: Bar) -> None:
        self._peak = max(self._peak, bar.high)
        retr = 1 - bar.close / self._peak if self._peak else 0
        if self.state == "PUMPED" and retr * 100 >= self.cfg.retrace_pct:
            self._transition("RETRACING", f"retrace -{retr*100:.1f}%")
            # low_since MULAI DARI bar retrace ini (bukan low bar pump!)
            self._low_since = bar.low
            self._absorb_streak = 0
        elif self.state == "RETRACING":
            # rebound sebelum absorb -> kembali PUMPED
            if bar.close > self._peak * 0.98:
                self._transition("PUMPED", "rebound sebelum absorb — kembali PUMPED")
            else:
                self._low_since = min(self._low_since, bar.low)

    def _try_absorb(self, bar: Bar) -> dict | None:
        cfg = self.cfg
        if bar.low > self._low_since:
            self._absorb_streak += 1
        else:
            self._low_since = bar.low
            self._absorb_streak = 0

        if self._absorb_streak >= cfg.absorb_bars and bar.low > self._low_since:
            entry_px = bar.close
            self._entry = {
                "price": entry_px, "ts": bar.ts,
                "tp": entry_px * (1 + cfg.tp_pct / 100),
                "sl": entry_px * (1 + cfg.sl_pct / 100),
                "bars": 0,
            }
            self._transition("IN_POSITION", f"entry @ ${entry_px:.6f} setelah absorb {self._absorb_streak} bar")
            self._absorb_streak = 0
            return {"kind": "BUY", "token": self.token, "symbol": self.symbol,
                    "price": entry_px, "usd": cfg.capital_usd,
                    "msg": f"entry {self.symbol} @ ${entry_px:.6f}"}
        return None

    # ---------- exit logic ----------
    def _manage_exit(self, bar: Bar) -> dict | None:
        cfg = self.cfg
        e = self._entry
        e["bars"] += 1
        e["peak_after"] = max(e.get("peak_after", e["price"]), bar.high)

        # SL dicek dulu (konservatif, sesuai backtest)
        if bar.low <= e["sl"]:
            return self._close(bar, e["sl"], f"SL -{abs(cfg.sl_pct)}%")
        if bar.high >= e["tp"]:
            return self._close(bar, e["tp"], f"TP +{cfg.tp_pct:.0f}%")
        if e["bars"] >= cfg.max_hold_bars:
            return self._close(bar, bar.close, f"timeout {cfg.max_hold_bars} bar")
        return None

    def _close(self, bar: Bar, px: float, msg: str) -> dict:
        e = self._entry
        outcome = px / e["price"] - 1
        pnl = self.cfg.capital_usd * outcome
        ev = {"kind": "SELL", "token": self.token, "symbol": self.symbol,
              "price": px, "usd": pnl, "outcome_pct": outcome * 100, "msg": msg}
        self._entry = None
        self._transition("WATCHING", f"exit {msg} ({outcome*100:+.1f}%)")
        self._baseline = 0.0
        self._peak = 0.0
        return ev

    def _transition(self, new: str, note: str) -> None:
        self.state = new
        self.last_note = note
