"""Per-regime strategy modules — menerima bar stream, menghasilkan events.

Regime A: trenches FROZEN logic (pump100/ret30/absorb8/TP 40-80-150/SL -35)
Regime B: momentum (entry continuation, trailing 15%, TP terbuka, max 14d)
Regime C: post-pump dip (param per kelas mcap, dari backtest 31/08)
Regime D: migrated (demand bertahan, trailing 20%/SL20/max 14d)
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class StrategyState:
    """State strategy untuk satu token (di-restore antar cycle)."""
    regime: str = "A_EARLY"
    baseline: float = 0.0
    peak: float = 0.0
    low_since_retrace: float = float("inf")
    absorb_streak: int = 0
    entry: dict | None = None        # {price, ts, tp, sl, trail_peak, bars}
    tp_tiers_used: list = field(default_factory=list)
    migrated_price: float = 0.0
    migrated_bars: int = 0


def on_bar(state: StrategyState, cfg, regime: str, bar, mcap_usd: float = 0.0) -> dict | None:
    """Proses 1 bar (4h) sesuai regime. Return event dict atau None."""
    # update trail umum
    if state.entry:
        state.entry["bars"] = state.entry.get("bars", 0) + 1
        state.entry["trail_peak"] = max(state.entry.get("trail_peak", state.entry["price"]), bar.high)
    state.peak = max(state.peak, bar.high)

    # posisi terbuka → kelola exit dulu (SL dulu = konservatif)
    if state.entry:
        return _manage_exit(state, cfg, regime, bar)

    # tidak ada posisi → periksa entry sesuai regime
    if regime == "B_MOMENTUM":
        return _entry_momentum(state, cfg, bar)
    if regime == "C_POSTPUMP":
        return _entry_postpump(state, cfg, bar, mcap_usd)
    if regime == "D_MIGRATED":
        return _entry_migrated(state, cfg, bar)
    # A_EARLY / lainnya
    return _entry_early(state, cfg, bar)


# ---------------- regime A: EARLY (trenches FROZEN) ----------------
def _entry_early(state: StrategyState, cfg, bar) -> dict | None:
    c = cfg
    if state.baseline == 0.0:
        state.baseline = bar.low
    if bar.low < state.baseline:
        state.baseline = bar.low
    if bar.close >= state.baseline * (1 + c.early_pump_pct / 100):
        state.peak = max(state.peak, bar.high)
        state.regime = "C_POSTPUMP_PENDING"  # mulai track retrace
        return {"kind": "PUMP_DETECTED", "msg": f"pump +{(bar.close/state.baseline-1)*100:.0f}%"}
    return None


# ---------------- regime B: MOMENTUM ----------------
def _entry_momentum(state: StrategyState, cfg, bar) -> dict | None:
    c = cfg
    # PDF bab 24 #2: volume↑ holders↑ liq↑ + close dekat peak = momentum entry
    # (vol/liq flags sudah dihitung classifier; di sini cukup close_near_peak guard)
    if state.peak > 0 and bar.close >= state.peak * (c.mom_close_near_peak_pct):
        entry_px = bar.close
        state.entry = {"price": entry_px, "ts": bar.ts,
                       "trail_pct": c.mom_trail_pct / 100,
                       "sl_px": entry_px * (1 + c.mom_sl_pct / 100),
                       "trail_peak": entry_px, "bars": 0,
                       "max_bars": c.mom_max_hold_bars}
        state.peak = entry_px
        return {"kind": "BUY", "price": entry_px,
                "msg": f"momentum entry @ ${entry_px:.6f} (near peak, demand hidup)"}
    return None


# ---------------- regime C: POST-PUMP (per kelas mcap) ----------------
def _entry_postpump(state: StrategyState, cfg, bar, mcap_usd: float) -> dict | None:
    c = cfg
    major = mcap_usd >= c.c_major_mcap
    pump_th = c.c_major_pump if major else c.c_micro_pump
    retr_th = c.c_major_retrace if major else c.c_micro_retrace
    tp = c.c_major_tp if major else c.c_micro_tp
    sl = c.c_major_sl if major else c.c_micro_sl

    # baseline pump detection
    if state.baseline == 0.0 or bar.low < state.baseline:
        if state.peak == 0.0 or state.peak <= bar.high:
            state.baseline = min(state.baseline or bar.low, bar.low)
    if state.baseline > 0 and bar.close >= state.baseline * (1 + pump_th / 100):
        state.peak = max(state.peak, bar.high)

    if state.peak > 0:
        retr = 1 - bar.close / state.peak
        if retr * 100 >= retr_th:
            state.low_since_retrace = min(state.low_since_retrace, bar.low)
            if bar.low > state.low_since_retrace:
                state.absorb_streak += 1
            else:
                state.low_since_retrace = bar.low
                state.absorb_streak = 0
            if state.absorb_streak >= c.c_absorb_bars:
                entry_px = bar.close
                state.entry = {"price": entry_px, "ts": bar.ts,
                               "tp_px": entry_px * (1 + tp / 100),
                               "sl_px": entry_px * (1 + sl / 100),
                               "bars": 0, "max_bars": c.c_max_hold_bars}
                state.absorb_streak = 0
                return {"kind": "BUY", "price": entry_px,
                        "msg": f"post-pump entry @ ${entry_px:.6f} "
                               f"({'MAJOR' if major else 'MICRO'} param: ret {retr_th:.0f}% TP {tp:.0f}%)"
                               f" [retrace {retr*100:.1f}%]"}
    return None


# ---------------- regime D: MIGRATED ----------------
def _entry_migrated(state: StrategyState, cfg, bar) -> dict | None:
    c = cfg
    if state.migrated_price == 0.0:
        state.migrated_price = bar.close
        return None
    state.migrated_bars += 1
    # demand bertahan: close >= migration*0.95 selama 3 bar
    if bar.close >= state.migrated_price * 0.95 and state.migrated_bars >= c.d_demand_hold_bars:
        entry_px = bar.close
        state.entry = {"price": entry_px, "ts": bar.ts,
                       "trail_pct": c.d_trail_pct / 100,
                       "sl_px": entry_px * (1 + c.d_sl_pct / 100),
                       "trail_peak": entry_px, "bars": 0,
                       "max_bars": c.d_max_hold_bars}
        return {"kind": "BUY", "price": entry_px,
                "msg": f"migrated entry @ ${entry_px:.6f} (demand bertahan {c.d_demand_hold_bars} bar)"}
    if bar.close < state.migrated_price * 0.95:
        state.migrated_price = bar.close  # reset demand baseline ke harga baru
        state.migrated_bars = 0
    return None


# ---------------- exit management (SL dulu = konservatif) ----------------
def _manage_exit(state: StrategyState, cfg, regime: str, bar) -> dict | None:
    e = state.entry
    # trailing (regime B & D)
    if "trail_pct" in e:
        e["trail_peak"] = max(e["trail_peak"], bar.high)
        trail_px = e["trail_peak"] * (1 - e["trail_pct"])
        if bar.close < trail_px and e["bars"] >= 1:
            return _close(state, cfg, bar, bar.close, f"trailing {e['trail_pct']*100:.0f}% dari peak")
        if bar.low <= e["sl_px"]:
            return _close(state, cfg, bar, e["sl_px"], f"SL {e['sl_px']:.6f}")
        if e["bars"] >= e.get("max_bars", 42):
            return _close(state, cfg, bar, bar.close, f"timeout {e['max_bars']} bar")
        return None

    # fixed TP/SL (regime A & C)
    if bar.low <= e["sl_px"]:
        return _close(state, cfg, bar, e["sl_px"], "SL")
    if bar.high >= e["tp_px"]:
        # regime A multi-tier TP; C single TP
        return _close(state, cfg, bar, e["tp_px"], "TP")
    if e["bars"] >= e.get("max_bars", 42):
        return _close(state, cfg, bar, bar.close, "timeout")
    return None


def _close(state: StrategyState, cfg, bar, px: float, msg: str) -> dict:
    e = state.entry
    outcome = px / e["price"] - 1
    ev = {"kind": "SELL", "price": px, "outcome_pct": outcome * 100, "msg": msg}
    state.entry = None
    state.peak = 0.0
    state.baseline = 0.0
    state.low_since_retrace = float("inf")
    state.absorb_streak = 0
    return ev
