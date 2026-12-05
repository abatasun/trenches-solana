"""Regime strategy base — Event, OpenPosition, RegimeStrategy ABC."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Event:
    kind: str                        # BUY | SELL | NOTE
    price: float
    usd: float = 0.0
    msg: str = ""
    regime: str = ""
    outcome_pct: float | None = None  # hanya utk SELL
    ctx: dict = field(default_factory=dict)  # konteks keputusan utk evaluasi parameter


@dataclass
class OpenPosition:
    price: float
    ts: float
    tp_px: float | None = None       # fixed TP (A & C)
    sl_px: float = 0.0
    trail_pct: float | None = None   # trailing (B & D)
    trail_peak: float = 0.0
    bars: int = 0
    max_bars: int = 42
    mfe_pct: float = 0.0             # max favorable excursion sejak entry (%)
    mfe_bars: int = 0                # bar ke berapa MFE tercapai (bars_to_MFE utk kajian time-stop)
    entry_cost_pct: float | None = None  # estimasi all-in entry cost (%) — di-set engine saat BUY


class RegimeStrategy:
    """Base class. Subclass implement on_bar; regime change = handover eksplisit."""
    regime: str = ""

    def __init__(self, cfg, token: str, symbol: str, capital: float):
        self.cfg = cfg
        self.token = token
        self.symbol = symbol
        self.capital = capital
        self.pos: OpenPosition | None = None

    def on_regime_change(self, new_regime: str, token_state) -> None:
        """Handover: posisi terbuka DIPERTAHANKAN; state strategi lama direset.
        Strategy baru dibuat fresh dengan data warisan eksplisit."""
        self.regime = new_regime

    def _update_mfe(self, bar) -> None:
        """MFE tracking per bar (data utk kajian time-stop: bars_to_MFE distribusi)."""
        e = self.pos
        if e is None:
            return
        mfe = (bar.high / e.price - 1) * 100
        if mfe > e.mfe_pct:
            e.mfe_pct = mfe
            e.mfe_bars = e.bars

    def _exit(self, bar, px: float, msg: str) -> Event:
        e = self.pos
        outcome = px / e.price - 1
        pnl = self.capital * outcome
        ev = Event(kind="SELL", price=px, usd=pnl, msg=msg, regime=self.regime,
                   outcome_pct=outcome * 100)
        ev.ctx["bars_to_mfe"] = e.mfe_bars
        ev.ctx["mfe_pct"] = round(e.mfe_pct, 1)
        if e.entry_cost_pct is not None:
            ev.ctx["entry_cost_pct"] = round(e.entry_cost_pct, 2)
        self.pos = None
        return ev

    def _manage_common(self, bar) -> Event | None:
        e = self.pos
        e.bars += 1
        self._update_mfe(bar)
        if bar.low <= e.sl_px:
            return self._exit(bar, e.sl_px, f"SL {e.sl_px:.6f}")
        if e.bars >= e.max_bars:
            return self._exit(bar, bar.close, f"timeout {e.max_bars} bar")
        return None


class ExitOnlyStrategy(RegimeStrategy):
    """K4 fix — kelola posisi warisan lintas-regime dgn param ASAL (frozen).

    Dipakai saat regime change / restart dengan posisi terbuka: pos tidak
    di-re-interpretasi oleh strategi regime baru, tapi dikelola sampai exit
    pakai sl_px/tp_px/trail_pct/max_bars yang di-set saat entry. TIDAK pernah
    entry baru (regime sekarang sudah bukan regime entry tsb).

    K50: cut-loss dini K45 diperluas ke jalur exit-only — A/B counterfactual
    journal 01-09 Sep: 20/101 exit-only (20%) = "never-woke-up" (MFE<10%,
    outcome <-12%), total saving $3.434 (~$429/hari, diskon 30% masih ~$301/hari),
    NOL korban by design (MFE>=10 tidak tersentuh). Parameter sama dgn K45 C.
    """
    regime = "EXIT_ONLY"

    def __init__(self, cfg, token: str, symbol: str, capital: float):
        super().__init__(cfg, token, symbol, capital)
        self._cut_early_done = False  # K50: sekali saja seumur strategi

    def on_bar(self, bar) -> Event | None:
        e = self.pos
        if e is None:
            return None
        e.bars += 1
        self._update_mfe(bar)
        # K50: cut-loss dini (param K45, sama dgn PostPumpStrategy) — cek
        # SEBELUM trailing/SL. Hanya sekali (flag) agar tidak re-cut di bar
        # berikutnya jika bar.low menyentuh -12% tapi close recover.
        cfg = self.cfg
        if (not self._cut_early_done
                and e.bars >= getattr(cfg, "c_cutloss_bars", 2)
                and e.mfe_pct < getattr(cfg, "c_cutloss_mfe_pct", 10.0)):
            cl_px = e.price * (1 - getattr(cfg, "c_cutloss_exit_pct", 12.0) / 100)
            if bar.low <= cl_px:
                self._cut_early_done = True
                return self._exit(bar, cl_px,
                                  f"cut-loss dini {getattr(cfg, 'c_cutloss_exit_pct', 12.0):.0f}% "
                                  f"(MFE {e.mfe_pct:.0f}%<{getattr(cfg, 'c_cutloss_mfe_pct', 10.0):.0f}% "
                                  f"setelah {e.bars} bar) — K50 exit-only")
        if e.trail_pct is not None:
            e.trail_peak = max(e.trail_peak, bar.high)
            trail_px = e.trail_peak * (1 - e.trail_pct)
            if e.bars >= 1 and bar.close < trail_px:
                return self._exit(bar, bar.close,
                                  f"trailing {e.trail_pct*100:.0f}% dari peak (exit-only)")
        if bar.low <= e.sl_px:
            return self._exit(bar, e.sl_px, f"SL (exit-only)")
        if e.tp_px is not None and bar.high >= e.tp_px:
            return self._exit(bar, e.tp_px, "TP (exit-only)")
        if e.bars >= e.max_bars:
            return self._exit(bar, bar.close, f"timeout {e.max_bars} bar (exit-only)")
        return None
