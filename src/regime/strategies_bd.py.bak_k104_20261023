"""Regime B & D strategies — v2.2.

Regime B: MOMENTUM CONTINUATION (PDF bab 24 #2)
  Entry: close >= peak*0.90 (demand hidup, dekat peak)
  Exit: trailing 15% dari peak-after-entry, hard SL -15%, max 14 hari
  Tidak ada retrace requirement — regime demand masih hidup.

Regime D: MIGRATED (PDF bab 3-D)
  Trigger: launchpad → AMM migration, demand bertahan 3 bar post-migration
  Entry: close >= migration_price*0.95 selama 3 bar
  Exit: trailing 15% (K-P2 09/10; dulu 20%), hard SL -20%, max 14 hari
"""
from __future__ import annotations

from .base import Event, OpenPosition, RegimeStrategy


class MomentumStrategy(RegimeStrategy):
    regime = "B_MOMENTUM"

    def __init__(self, cfg, token, symbol, capital):
        super().__init__(cfg, token, symbol, capital)
        self.peak = 0.0  # di-set engine dari bars (48h peak)

    def on_bar(self, bar) -> Event | None:
        c = self.cfg
        if self.pos:
            e = self.pos
            self._tick_bar(bar)
            self._update_mfe(bar)
            # SL hard dulu
            if bar.low <= e.sl_px:
                return self._exit(bar, e.sl_px, f"SL {c.mom_sl_pct:.0f}%")
            # K30: TP +30% fixed — mengunci satu-bar pump (0 TP hit di 21 trade)
            if e.tp_px is not None and bar.high >= e.tp_px:
                return self._exit(bar, e.tp_px, f"TP +{c.mom_tp_pct:.0f}%")
            # trailing 15% dari peak-after-entry
            trail_px = e.trail_peak * (1 - c.mom_trail_pct / 100)
            # K-P4 (13/10): trigger INTRA-BAR (low <= level), fill di level — konsisten dgn SL.
            # Bukti A/B path-sama: lihat catatan lengkap di base.py (ExitOnlyStrategy).
            if e.bars >= 1 and bar.low <= trail_px:
                return self._exit(bar, trail_px, f"trailing {c.mom_trail_pct:.0f}% dari peak")
            if bar.high > e.trail_peak:
                e.trail_peak = bar.high
            # timeout
            if self._is_timeout(bar):
                return self._exit(bar, bar.close, f"timeout {c.mom_max_hold_bars} bar")
            return None

        # entry: close dekat peak (demand hidup) — classifier sudah verifikasi vol/liq
        if self.peak > 0 and bar.close >= self.peak * (c.mom_close_near_peak_pct / 100):
            entry_px = bar.close
            self.pos = OpenPosition(
                price=entry_px, ts=bar.ts,
                sl_px=entry_px * (1 + c.mom_sl_pct / 100),
                tp_px=entry_px * (1 + c.mom_tp_pct / 100),
                trail_pct=c.mom_trail_pct / 100,
                trail_peak=entry_px, bars=0,
                max_bars=c.mom_max_hold_bars)
            self.peak = entry_px
            return Event(kind="BUY", price=entry_px, usd=self.capital,
                         regime=self.regime,
                         ctx={"near_peak_pct": round(bar.close / self.peak * 100, 1) if self.peak else ""},
                         msg=f"MOMENTUM entry @ ${entry_px:.6f} (dekat peak, demand hidup, TP {c.mom_tp_pct:.0f}%)")
        # update peak historis setelah entry-check (peak = reference, bukan bar sekarang)
        self.peak = max(self.peak, bar.high)
        return None


class MigratedStrategy(RegimeStrategy):
    regime = "D_MIGRATED"

    def __init__(self, cfg, token, symbol, capital):
        super().__init__(cfg, token, symbol, capital)
        self.migration_price = 0.0   # harga saat migration terdeteksi
        self.demand_bars = 0

    def on_bar(self, bar) -> Event | None:
        c = self.cfg
        if self.pos:
            e = self.pos
            self._tick_bar(bar)
            self._update_mfe(bar)
            if bar.low <= e.sl_px:
                return self._exit(bar, e.sl_px, f"SL {c.d_sl_pct:.0f}%")
            # K30: TP +40% fixed — mengunci runner D (sim +$1.100 vs -$1.840)
            if e.tp_px is not None and bar.high >= e.tp_px:
                return self._exit(bar, e.tp_px, f"TP +{c.d_tp_pct:.0f}%")
            trail_px = e.trail_peak * (1 - c.d_trail_pct / 100)
            # K-P4 (13/10): trigger INTRA-BAR (low <= level), fill di level
            if e.bars >= 1 and bar.low <= trail_px:
                return self._exit(bar, trail_px, f"trailing {c.d_trail_pct:.0f}% dari peak")
            if bar.high > e.trail_peak:
                e.trail_peak = bar.high
            if self._is_timeout(bar):
                return self._exit(bar, bar.close, f"timeout {c.d_max_hold_bars} bar")
            return None

        if self.migration_price == 0.0:
            # anti-crash-basis (lesson 0xb1366b -20%): bar dgn range >70% = crash/pump
            # ekstrem — BUKAN basis migrasi sehat. Tunda anchor ke bar stabil.
            bar_range = (bar.high - bar.low) / bar.low if bar.low > 0 else 0
            if bar_range > 0.70:
                return None
            self.migration_price = bar.close
            return None

        # demand bertahan: close >= migration*0.95 DAN tidak ada crash bar di antaranya
        bar_range = (bar.high - bar.low) / bar.low if bar.low > 0 else 0
        if bar_range > 0.70:
            self.demand_bars = 0  # crash di tengah = demand TIDAK bertahan (bab 13)
            return None
        if bar.close >= self.migration_price * 0.95:
            if self._new_bar(bar, "demand_d"):   # FIX B2 07/10 (dulu per-sweep)
                self.demand_bars += 1
            if self.demand_bars >= c.d_demand_hold_bars:
                entry_px = bar.close
                self.pos = OpenPosition(
                    price=entry_px, ts=bar.ts,
                    sl_px=entry_px * (1 + c.d_sl_pct / 100),
                    tp_px=entry_px * (1 + c.d_tp_pct / 100),
                    trail_pct=c.d_trail_pct / 100,
                    trail_peak=entry_px, bars=0,
                    max_bars=c.d_max_hold_bars)
                self.demand_bars = 0
                return Event(kind="BUY", price=entry_px, usd=self.capital,
                             regime=self.regime,
                             msg=f"MIGRATED entry @ ${entry_px:.6f} "
                                 f"(demand bertahan {c.d_demand_hold_bars} bar post-migration)")
        else:
            # dump di bawah 95% → reset demand baseline & counter
            self.migration_price = bar.close
            self.demand_bars = 0
        return None
