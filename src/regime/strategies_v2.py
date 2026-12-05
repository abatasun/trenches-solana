"""Regime strategies v2 — satu class per regime, interface seragam.

RegimeStrategy ABC:
  on_bar(bar) -> Event | None      # proses 1 bar 4h
  on_regime_change(new_regime, token_state)  # handover eksplisit
Event: {kind: BUY|SELL|NOTE, price, usd, msg, regime}

Prinsip: strategy state KEIL (hanya field yang dipakai regime itu),
handover eksplisit saat regime berganti, tidak ada field campur.
"""
from __future__ import annotations

from .base import Event, OpenPosition, RegimeStrategy


class EarlyStrategy(RegimeStrategy):
    """Port trenches: pump>=100% → retrace>=30% → absorb 8 bar → reclaim
    → TP 40/80/150 (bertahap) / SL -35% / umur <72j."""
    regime = "A_EARLY"

    def __init__(self, cfg, token, symbol, capital):
        super().__init__(cfg, token, symbol, capital)
        self.baseline = 0.0
        self.peak = 0.0
        self.low_since = float("inf")
        self.absorb = 0
        self.reclaim_level = 0.0
        self.pumped = False
        # PDF bab 8: 3 tranche (E1 reclaim 40% / E2 retest 30% / E3 momentum 30%)
        self.tranches: list = []   # [{price, usd}]
        self.tranche_capital = [0.40, 0.30, 0.30]

    def _remaining_capital(self) -> float:
        used = sum(t["usd"] for t in self.tranches)
        return self.capital - used

    def _next_tranche(self) -> int | None:
        return len(self.tranches) if len(self.tranches) < 3 else None

    def _avg_entry(self) -> float:
        tot_usd = sum(t["usd"] for t in self.tranches)
        if tot_usd <= 0:
            return 0.0
        return sum(t["price"] * t["usd"] for t in self.tranches) / tot_usd

    def _open_or_add(self, bar, frac: float, msg: str) -> Event:
        usd = self.capital * frac
        if not self.tranches:
            self.pos = OpenPosition(
                price=bar.close, ts=bar.ts,
                tp_px=bar.close * (1 + self.cfg.early_tp_pct[0] / 100),
                sl_px=bar.close * (1 + self.cfg.early_sl_pct / 100),
                bars=0, max_bars=42)
        # update avg entry & SL ke weighted avg
        self.tranches.append({"price": bar.close, "usd": usd})
        avg = self._avg_entry()
        self.pos.price = avg
        self.pos.sl_px = avg * (1 + self.cfg.early_sl_pct / 100)
        ctx = {"absorb_bars": self.absorb, "retrace_pct": round((1 - bar.close / self.peak) * 100, 1) if self.peak else "",
               "tranche": len(self.tranches)}
        return Event(kind="BUY", price=bar.close, usd=usd,
                     regime=self.regime, msg=msg, ctx=ctx)

    def on_bar(self, bar) -> Event | None:
        c = self.cfg
        if self.pos:
            return self._manage_early(bar)

        if not self.pumped:
            if self.baseline == 0.0 or bar.low < self.baseline:
                self.baseline = bar.low
            if self.baseline > 0 and bar.close >= self.baseline * (1 + c.early_pump_pct / 100):
                self.pumped = True
                self._retrace_started = False
                self.peak = max(bar.high, bar.close)
                self.low_since = bar.low
                self.absorb = 0
            return None

        # pumped → track retrace & absorb
        self.peak = max(self.peak, bar.high)
        retr = 1 - bar.close / self.peak
        if retr * 100 >= c.early_retrace_pct:
            if not getattr(self, "_retrace_started", False):
                self._retrace_started = True
                self.low_since = bar.low  # reset ke low bar retrace pertama (lesson Major Dip)
                self.absorb = 0
            if bar.low > self.low_since:
                if self._new_bar(bar, "absorb_early"):   # FIX B2 07/10 (dulu per-sweep)
                    self.absorb += 1
            else:
                self.low_since = bar.low
                self.absorb = 0
        # absorb tercapai → tunggu reclaim (PDF bab 8): close >= low_dip × 1.10
        # entry check DI LUAR blok retrace — reclaim terjadi saat retr mengecil (harga naik).
        if self._retrace_started and self.absorb >= c.early_absorb_bars:
            self.reclaim_level = self.low_since * 1.10
            if bar.close >= self.reclaim_level and self._next_tranche() == 0:
                return self._open_or_add(bar, self.tranche_capital[0],
                    f"EARLY E1 (reclaim) @ ${bar.close:.6f} 40% capital (absorb {self.absorb} bar)")
        return None

    def _manage_early(self, bar) -> Event | None:
        e = self.pos
        self._tick_bar(bar)
        self._update_mfe(bar)
        if bar.low <= e.sl_px:
            return self._exit(bar, e.sl_px, f"SL -35% (avg ${e.price:.6f})")
        # E2 retest: harga kembali ke area reclaim tanpa breakdown SL
        nxt = self._next_tranche()
        if nxt == 1 and bar.low <= self.reclaim_level * 1.05 and bar.close > e.sl_px * 1.2:
            return self._open_or_add(bar, self.tranche_capital[1],
                f"EARLY E2 (retest) @ ${bar.close:.6f} 30% capital")
        # E3 momentum: new high di atas peak tranche sebelumnya
        if nxt == 2 and bar.close > max(t["price"] for t in self.tranches) * 1.03:
            return self._open_or_add(bar, self.tranche_capital[2],
                f"EARLY E3 (momentum) @ ${bar.close:.6f} 30% capital")
        tp1_px = e.price * (1 + self.cfg.early_tp_pct[0] / 100)
        if bar.high >= tp1_px:
            return self._exit(bar, tp1_px, f"TP1 +{self.cfg.early_tp_pct[0]:.0f}%")
        if self._is_timeout(bar):
            return self._exit(bar, bar.close, f"timeout {e.max_bars} bar")
        return None


# ══════════════════ Regime C: POST-PUMP (param per kelas mcap) ══════════════════
class PostPumpStrategy(RegimeStrategy):
    """Port Major Dip + trenches muda: pump → retrace (per kelas) → absorb →
    entry → TP fixed / SL fixed."""
    regime = "C_POSTPUMP"

    def __init__(self, cfg, token, symbol, capital, mcap_usd: float = 0.0):
        super().__init__(cfg, token, symbol, capital)
        self.mcap = mcap_usd
        self.baseline = 0.0
        self.peak = 0.0
        self.low_since = float("inf")
        self.absorb = 0
        self.pumped = False
        # PDF bab 13 Type-2: lower highs + repeated rejection = DISTRIBUTION
        self.rally_high = 0.0
        self.lower_high_count = 0
        self.distribution_blocked = False
        self._prev_bar_high = 0.0
        # [K114 24/10] anti-grind-down (kasus NMD): state ringan, diuji murni.
        self._k114_rejects: list[bool] = []   # sliding window rejection per bar
        self._k114_dumps: list[float] = []    # ts bar dump-bar terakhir (bar.ts)
        self._k114_prev_high: float = 0.0     # high bar sebelumnya (reclaim check)

    @property
    def major(self) -> bool:
        return self.mcap >= self.cfg.c_major_mcap

    def _k114_blocked(self, bar, force: bool = False) -> str | None:
        """K114 — 3 guard anti-grind-down saat entry bar datang. Pure-ish:
        hanya baca cfg + state ringan. Return alasan blok / None = lolos.
        Aktif HANYA bila cfg.k114_grind_gate (rollback: False + restart);
        force=True utk lane shadow (vonis tanpa mengubah keputusan)."""
        c = self.cfg
        if not force and not getattr(c, "k114_grind_gate", False):
            return None
        # (a) sliding-window rejection: ≥N rejection dalam M bar terakhir
        win = list(self._k114_rejects[-max(1, int(c.k114_window_bars)):])
        if len(win) >= max(1, int(c.k114_window_bars)) and sum(win) >= c.k114_reject_streak_bars:
            return (f"K114 reject-window {sum(win)}/{len(win)} "
                    f"(≥{c.k114_reject_streak_bars:.0f} dalam {c.k114_window_bars:.0f} bar)")
        # (b) dump-bar segar: close < 78% high dalam N bar terakhir
        fresh = c.k114_dump_fresh_bars * 14400
        for ts in self._k114_dumps:
            if bar.ts - ts <= fresh:
                return f"K114 dump-bar segar (close<{c.k114_dump_close_high_ratio:.0%} high, {int((bar.ts - ts) / 3600)}j lalu)"
        # (c) reclaim-confirm à la flip Unicrit: bar entry wajib up-close —
        # close >= high bar sebelumnya × rasio. Unicrit tak pernah pasang ask
        # sebelum flip; versi longinya = jangan entry sebelum close menembus
        # high bar sebelumnya (toleransi 0.5%).
        if (self._k114_prev_high > 0
                and bar.close < self._k114_prev_high * c.k114_reclaim_ratio):
            return (f"K114 no-reclaim: close ${bar.close:.6g} < "
                    f"prev-high ${self._k114_prev_high:.6g} ×{c.k114_reclaim_ratio}")
        return None

    def on_bar(self, bar) -> Event | None:
        # [K114 24/10] perbarui window rejection/dump SEBELUM inner — state bar
        # baru harus terlihat oleh guard entry di bar yang sama. Sekali per bar
        # 4h baru (sweep ulang bar sama tidak menduplikasi state).
        if self._new_bar(bar, "k114"):
            c = self.cfg
            # rejection ala bab 13: close lemah DAN masih under rally-high
            # (bar pump volatil dgn close rendah TAPI bikin ATH = bar kuat,
            # bukan rejection — tanpa syarat ini window salah hitung).
            _under_rally = (bool(self.rally_high)
                            and bar.high < self.rally_high * c.k114_under_rally_ratio)
            _rej = (bar.close < bar.high * c.k114_reject_close_high_ratio
                    and _under_rally)
            self._k114_rejects.append(bool(_rej))
            _w = max(1, int(c.k114_window_bars))
            del self._k114_rejects[:-_w]
            if bar.close < bar.high * c.k114_dump_close_high_ratio:
                self._k114_dumps.append(float(bar.ts))
                del self._k114_dumps[:-10]
            self._k114_prev_high = float(getattr(self, "_k114_last_high", 0.0) or 0.0)
            self._k114_last_high = float(bar.high)
        ev = self._on_bar_inner(bar)
        # FIX B2 07/10: transisi rejection dievaluasi HANYA saat bar 4h baru —
        # bar yang sama disuap berulang bikin transisi palsu/terlewat.
        if self._new_bar(bar, "lhc"):
            cur = getattr(self, "_cur_rejection", False)
            if cur and not getattr(self, "_prev_rejection", False):
                self.lower_high_count += 1
                if self.lower_high_count >= 2:
                    self.distribution_blocked = True
            self._prev_rejection = cur
        return ev

    def _on_bar_inner(self, bar) -> Event | None:
        c = self.cfg
        self._cur_rejection = False  # default per bar
        pump_th = c.c_major_pump if self.major else c.c_micro_pump
        retr_th = c.c_major_retrace if self.major else c.c_micro_retrace
        tp = c.c_major_tp if self.major else c.c_micro_tp
        sl = c.c_major_sl if self.major else c.c_micro_sl

        if self.pos:
            e = self.pos
            self._tick_bar(bar)
            self._update_mfe(bar)
            # K30: trailing 20% dari peak (menggantikan TP-only) — data MFE:
            # 45% trade C sempat >=+40%, 20% di zona +15-40 yang dulu tersia-siakan
            # K45: cut-loss dini — cek SEBELUM trail (cut -12% lebih dangkal dari trail -15%)
            # [K112] induk switch: cutloss_enabled=False → jalur ini no-op semua regime.
            if (getattr(c, "cutloss_enabled", True)
                    and e.bars >= c.c_cutloss_bars and e.mfe_pct < c.c_cutloss_mfe_pct):
                cl_px = e.price * (1 - c.c_cutloss_exit_pct / 100)
                if bar.low <= cl_px:
                    return self._exit(bar, cl_px,
                                      f"cut-loss dini {c.c_cutloss_exit_pct:.0f}% "
                                      f"(MFE {e.mfe_pct:.0f}%<{c.c_cutloss_mfe_pct:.0f}% "
                                      f"setelah {e.bars} bar) — K45")
            if e.trail_pct:
                # K68: MFE-aware trailing — peak cepat (<=k68_fast_peak_bars)
                # = trailing agresif (fast_trail_pct), bukan 15% standar
                eff_trail = e.trail_pct
                trail_tag = f"{e.trail_pct*100:.0f}%"
                if (e.bars <= self.cfg.k68_fast_peak_bars
                        and e.mfe_pct >= 15
                        and getattr(self.cfg, "k68_enabled", False)):
                    eff_trail = self.cfg.k68_fast_trail_pct / 100
                    trail_tag = f"{self.cfg.k68_fast_trail_pct:.0f}% K68"
                trail_px = e.trail_peak * (1 - eff_trail)
                # K-P4 (13/10): trigger INTRA-BAR (low <= level), fill di level; peak
                # diperbarui SETELAH cek agar urutan intra-bar tidak ambigu.
                if e.bars >= 1 and bar.low <= trail_px:
                    return self._exit(bar, trail_px,
                                      f"trailing {trail_tag} dari peak (K30)")
                if bar.high > e.trail_peak:
                    e.trail_peak = bar.high
            if bar.low <= e.sl_px:
                return self._exit(bar, e.sl_px, f"SL {sl:.0f}%")
            if e.tp_px is not None and bar.high >= e.tp_px:
                return self._exit(bar, e.tp_px, f"TP +{c.c_tp_keep:.0f}%")
            if self._is_timeout(bar):
                return self._exit(bar, bar.close, f"timeout {c.c_max_hold_bars} bar")
            return None

        if not self.pumped:
            if self.baseline == 0.0 or bar.low < self.baseline:
                self.baseline = bar.low
            if self.baseline > 0 and bar.close >= self.baseline * (1 + pump_th / 100):
                self.pumped = True
                self._retrace_started = False
                self.peak = max(bar.high, bar.close)
                self.rally_high = bar.high  # baseline utk lower-high tracking (bab 13)
                self._prev_bar_high = bar.high
                self.low_since = bar.low
                self.absorb = 0
            return None

        self.peak = max(self.peak, bar.high)
        # PDF bab 13 Type-2: repeated rejection dgn lower highs = DISTRIBUTION.
        # Flag di-set SETIAP bar (default False), counter di-update DI AKHIR wrapper.
        self._cur_rejection = False
        if (bar.close < bar.high * 0.97 and bool(self.rally_high)
                and bar.high < self.rally_high * 0.995):
            self._cur_rejection = True
        if bar.high > self.rally_high:
            self.rally_high = bar.high
            self.lower_high_count = 0  # new high reset (uptrend utuh)
        # counter diupdate di wrapper (setelah prev_rejection tersedia)
        retr = 1 - bar.close / self.peak
        if retr * 100 >= retr_th:
            if bar.low > self.low_since:
                if self._new_bar(bar, "absorb_c"):   # FIX B2 07/10 (dulu per-sweep)
                    self.absorb += 1
            else:
                self.low_since = bar.low
                self.absorb = 0
            if self.distribution_blocked:
                # [K145 04/11] SHADOW CDIST-BLOCKED — log-only, nol gate: catat
                # kandidat BUY C yang di-blok detektor distribusi bab 13 utk
                # pengukuran forward (counterfactual historis mustahil:
                # survivorship). Rollback: shadow_cdist_blocked_enabled=False.
                try:
                    from regime.shadow_cdist_blocked import observe_blocked as _scb
                    # K150: bar_ts wajib — guard px-stale (bar replay lama tidak dicatat)
                    # K151: full_addr=self.token → snapshot buy/sell DS inline (pacing 3s)
                    _scb(self.cfg, self.token, self.symbol,
                         lower_high_count=self.lower_high_count,
                         retrace_pct=round(retr * 100, 1),
                         absorb_bars=self.absorb, px=bar.close,
                         mcap_usd=(getattr(self, "_live_mcap_usd", None) or self.mcap or None),
                         bar_ts=float(bar.ts),
                         full_addr=self.token)
                except Exception as _e:  # K145: diagnosable — jangan silent saat debug awal
                    print(f"[K145] cdist shadow err: {_e}")
                return Event(kind="NOTE", price=bar.close, regime=self.regime,
                             msg=f"SKIP entry: distribusi terdeteksi ({self.lower_high_count} lower-highs, bab 13 Type-2)")
            # [K114 24/10] anti-grind-down: sliding-window rejection + dump-bar
            # segar + reclaim-confirm (pelajaran flip ladder Unicrit). Return
            # NOTE SKIP → engine membatalkan pos yang sudah dibuat (pola gate lain).
            _k114 = self._k114_blocked(bar)
            if _k114:
                return Event(kind="NOTE", price=bar.close, regime=self.regime,
                             msg=f"SKIP entry: {_k114}")
            # [K114-SHADOW] vonis log-only saat gate MATI (k114_grind_gate=False):
            # catat apa yang AKAN diblok — tanpa efek ke keputusan. File:
            # logs/regime_k114_shadow.jsonl. Aktif saat gate live = tidak menulis.
            if (not getattr(c, "k114_grind_gate", False)
                    and getattr(c, "k114_shadow_enabled", True)):
                _sh = self._k114_blocked(bar, force=True)
                if _sh and getattr(self, "_k114_shadow_bar_ts", 0.0) != float(bar.ts):
                    self._k114_shadow_bar_ts = float(bar.ts)
                    try:
                        import json as _json
                        import time as _time
                        from pathlib import Path as _P
                        _f = _P(__file__).resolve().parents[2] / "logs" / "regime_k114_shadow.jsonl"
                        _f.parent.mkdir(parents=True, exist_ok=True)
                        with open(_f, "a", encoding="utf-8") as _fh:
                            _fh.write(_json.dumps({
                                "ts": _time.time(), "bar_ts": float(bar.ts),
                                "token": self.token, "symbol": self.symbol,
                                "reason": _sh, "close": float(bar.close),
                                "mcap_usd": float(getattr(self, "_live_mcap_usd", 0.0) or self.mcap),
                            }, separators=(",", ":")) + "\n")
                    except Exception:
                        pass  # fail-open: shadow tidak boleh mengganggu trade
            if self.absorb >= c.c_absorb_bars and bar.low > self.low_since:
                # K89: mcap gate — mcap live dari state (bukan snapshot saat strategi dibuat)
                live_mcap = getattr(self, "_live_mcap_usd", 0.0) or self.mcap
                if c.c_entry_min_mcap and live_mcap < c.c_entry_min_mcap:
                    return Event(kind="NOTE", price=bar.close, regime=self.regime,
                                 msg=f"SKIP entry K89: mcap ${live_mcap:,.0f} < ${c.c_entry_min_mcap:,.0f} "
                                     f"(mcap<$164K WR14% -$16.7K sejak Sept)")
                entry_px = bar.close
                # [K131 04/11] trail per-tier: tier besar = trail rapat (8%), sisanya lane C.
                from regime.money import trail_tier_pct_for as _ttf
                _tt = _ttf(c, getattr(self, "_live_mcap_usd", 0.0) or self.mcap, c.c_trail_pct)
                _pinned = _tt is not None
                self.pos = OpenPosition(price=entry_px, ts=bar.ts,
                                        tp_px=entry_px * (1 + c.c_tp_keep / 100),
                                        sl_px=entry_px * (1 + sl / 100),
                                        trail_pct=(_tt if _pinned else c.c_trail_pct) / 100,
                                        trail_peak=entry_px,
                                        bars=0, max_bars=c.c_max_hold_bars,
                                        tier_trail_pinned=_pinned)
                return Event(kind="BUY", price=entry_px, usd=self.capital,
                             regime=self.regime,
                             ctx={"retrace_pct": round(retr * 100, 1), "absorb_bars": self.absorb,
                                  "mcap_class": "MAJOR" if self.major else "MICRO",
                                  "lower_high_count": self.lower_high_count},
                             msg=f"POSTPUMP entry @ ${entry_px:.6f} "
                                 f"({'MAJOR' if self.major else 'MICRO'}: ret {retr_th:.0f}% TP {c.c_tp_keep:.0f}% SL {sl:.0f}% trail {c.c_trail_pct:.0f}%) "
                                 f"[retrace {retr*100:.1f}%, absorb {c.c_absorb_bars} bar]")
        return None
