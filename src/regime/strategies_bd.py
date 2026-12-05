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
            # K45/K109: cut-loss dini — 2 bar belum +10% → exit -12% (lebih dangkal
            # dari SL -15%). Port guard C ke B (A/B counterfactual nanti dari kohort).
            # [K112] induk switch cutloss_enabled=False → no-op (semua regime).
            if (getattr(c, "cutloss_enabled", True)
                    and getattr(c, "cutloss_all_regimes", False)
                    and e.bars >= c.c_cutloss_bars and e.mfe_pct < c.c_cutloss_mfe_pct):
                cl_px = e.price * (1 - c.c_cutloss_exit_pct / 100)
                if bar.low <= cl_px:
                    return self._exit(bar, cl_px,
                                      f"cut-loss dini {c.c_cutloss_exit_pct:.0f}% "
                                      f"(MFE {e.mfe_pct:.0f}%<{c.c_cutloss_mfe_pct:.0f}% "
                                      f"setelah {e.bars} bar) — K45/K109")
            # SL hard dulu
            if bar.low <= e.sl_px:
                return self._exit(bar, e.sl_px, f"SL {c.mom_sl_pct:.0f}%")
            # K30: TP +30% fixed — mengunci satu-bar pump (0 TP hit di 21 trade)
            if e.tp_px is not None and bar.high >= e.tp_px:
                return self._exit(bar, e.tp_px, f"TP +{c.mom_tp_pct:.0f}%")
            # trailing dari peak-after-entry — [K131 04/11] baca e.trail_pct posisi
            # (tier besar ter-pin 8%) dgn fallback cfg lane; dulu cfg saja sehingga
            # pin K131 tak berlaku di jalur bar 4h (K85 saja yang rapat).
            _tr = e.trail_pct if e.trail_pct is not None else c.mom_trail_pct / 100
            trail_px = e.trail_peak * (1 - _tr)
            # K-P4 (13/10): trigger INTRA-BAR (low <= level), fill di level — konsisten dgn SL.
            # Bukti A/B path-sama: lihat catatan lengkap di base.py (ExitOnlyStrategy).
            if e.bars >= 1 and bar.low <= trail_px:
                return self._exit(bar, trail_px, f"trailing {_tr*100:.0f}% dari peak")
            if bar.high > e.trail_peak:
                e.trail_peak = bar.high
            # timeout
            if self._is_timeout(bar):
                return self._exit(bar, bar.close, f"timeout {c.mom_max_hold_bars} bar")
            return None

        # entry: close dekat peak (demand hidup) — classifier sudah verifikasi vol/liq
        if self.peak > 0 and bar.close >= self.peak * (c.mom_close_near_peak_pct / 100):
            entry_px = bar.close
            _pre_peak = self.peak  # [K132] peak historis SEBELUM ditimpa (basis shadow)
            # [K131 04/11] trail per-tier: mcap entry >= $10M -> trail rapat (8%),
            # selaras TP tier +5% (RR tidak lagi -10% vs +5%). Bukan tier = lane.
            from regime.money import trail_tier_pct_for as _ttf
            _tt = _ttf(c, getattr(self, "_live_mcap_usd", 0.0) or 0.0, c.mom_trail_pct)
            _pinned = _tt is not None
            self.pos = OpenPosition(
                price=entry_px, ts=bar.ts,
                sl_px=entry_px * (1 + c.mom_sl_pct / 100),
                tp_px=entry_px * (1 + c.mom_tp_pct / 100),
                trail_pct=(_tt if _pinned else c.mom_trail_pct) / 100,
                trail_peak=entry_px, bars=0,
                max_bars=c.mom_max_hold_bars,
                tier_trail_pinned=_pinned)
            self.peak = entry_px
            # [K132 04/11] SHADOW ladder lower-high (LOG-ONLY, nol gate): ratio
            # entry vs peak historis strategi (proxy high-14d) utk evaluasi
            # forward kandidat G2 (replay OOS: buang -$193, 2/3 satu token ->
            # belum layak dipasang; akumulasi bukti dulu).
            if getattr(c, "b_ladder_shadow_enabled", False):
                try:
                    import json as _json
                    from pathlib import Path as _P
                    _ratio = (entry_px / _pre_peak) if _pre_peak > 0 else None
                    _f = _P(__file__).resolve().parents[2] / "logs" / "regime_b_ladder_shadow.jsonl"
                    _f.parent.mkdir(parents=True, exist_ok=True)
                    with open(_f, "a", encoding="utf-8") as _fh:
                        _fh.write(_json.dumps({
                            "ts": float(bar.ts), "token": self.token,
                            "symbol": self.symbol, "entry_px": float(entry_px),
                            "pre_entry_peak": float(_pre_peak),
                            "ratio": round(_ratio, 4) if _ratio else None,
                            "thr": float(getattr(c, "b_ladder_ratio_thr", 0.92)),
                            "mcap_usd": float(getattr(self, "_live_mcap_usd", 0.0) or 0.0),
                            "trail_tier_pct": _tt,
                        }, separators=(",", ":")) + "\n")
                except Exception:
                    pass  # fail-open: shadow tidak boleh mengganggu trade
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
            # K45/K109: cut-loss dini — 2 bar belum +10% → exit -12% (lebih dangkal
            # dari SL -20%). Port guard C ke D (A/B counterfactual nanti dari kohort).
            # [K112] induk switch cutloss_enabled=False → no-op (semua regime).
            if (getattr(c, "cutloss_enabled", True)
                    and getattr(c, "cutloss_all_regimes", False)
                    and e.bars >= c.c_cutloss_bars and e.mfe_pct < c.c_cutloss_mfe_pct):
                cl_px = e.price * (1 - c.c_cutloss_exit_pct / 100)
                if bar.low <= cl_px:
                    return self._exit(bar, cl_px,
                                      f"cut-loss dini {c.c_cutloss_exit_pct:.0f}% "
                                      f"(MFE {e.mfe_pct:.0f}%<{c.c_cutloss_mfe_pct:.0f}% "
                                      f"setelah {e.bars} bar) — K45/K109")
            if bar.low <= e.sl_px:
                return self._exit(bar, e.sl_px, f"SL {c.d_sl_pct:.0f}%")
            # K30: TP +40% fixed — mengunci runner D (sim +$1.100 vs -$1.840)
            if e.tp_px is not None and bar.high >= e.tp_px:
                return self._exit(bar, e.tp_px, f"TP +{c.d_tp_pct:.0f}%")
            # [K131 04/11] baca e.trail_pct posisi (tier besar ter-pin 8%), fallback lane.
            _tr = e.trail_pct if e.trail_pct is not None else c.d_trail_pct / 100
            trail_px = e.trail_peak * (1 - _tr)
            # K-P4 (13/10): trigger INTRA-BAR (low <= level), fill di level
            if e.bars >= 1 and bar.low <= trail_px:
                return self._exit(bar, trail_px, f"trailing {_tr*100:.0f}% dari peak")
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
                # [K131 04/11] trail per-tier (sama dgn lane B): tier besar = trail rapat.
                from regime.money import trail_tier_pct_for as _ttf
                _tt = _ttf(c, getattr(self, "_live_mcap_usd", 0.0) or 0.0, c.d_trail_pct)
                _pinned = _tt is not None
                self.pos = OpenPosition(
                    price=entry_px, ts=bar.ts,
                    sl_px=entry_px * (1 + c.d_sl_pct / 100),
                    tp_px=entry_px * (1 + c.d_tp_pct / 100),
                    trail_pct=(_tt if _pinned else c.d_trail_pct) / 100,
                    trail_peak=entry_px, bars=0,
                    max_bars=c.d_max_hold_bars,
                    tier_trail_pinned=_pinned)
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
