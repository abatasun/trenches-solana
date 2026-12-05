"""Trenches Playbook — State Machine untuk Post-Pump Reclaim.

PURE — no I/O, no side effects, no look-ahead.
Semua state tersimpan di instance. step(snapshot) -> list[Event].
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Optional

from .config import TrenchesConfig, MachineMetrics


# ──────────────────────────────────────────────
# Normalised market data snapshot (pure data)
# ──────────────────────────────────────────────
@dataclass(frozen=True)
class MarketSnapshot:
    ts: float              # epoch seconds
    price_usd: float
    volume_usd: float      # rolling (e.g. 5m) volume
    liquidity_usd: float
    holders: int | None = None
    top10_concentration: float | None = None
    pool_created_ts: float | None = None  # umur pool sesungguhnya (bukan umur data CSV)
    # GMGN security layer (di-supply dari luar oleh scan/gmgn.py — machine tetap pure)
    gmgn_security: dict | None = None  # {is_honeypot, rug_ratio, sell_tax, top10_holder_rate,
    #                                   renounced_mint, renounced_freeze, smart_degen_count,
    #                                   bundler_rate, rat_trader_rate}


# ──────────────────────────────────────────────
# Events yang dihasilkan machine
# ──────────────────────────────────────────────
class EventKind(Enum):
    NOTE = auto()          # state transition / log
    BUY_TRANCHE = auto()   # eksekusi beli tranche
    SELL_TP = auto()       # take-profit
    SELL_SL = auto()       # stop-loss
    SELL_TIME = auto()     # time-stop
    SELL_FULL = auto()     # exit total (death spiral detected)


@dataclass
class Event:
    kind: EventKind
    ts: float
    price_usd: float
    label: str = ""
    tranche: int = 0       # 1-3 untuk BUY_TRANCHE
    close_frac: float = 0.0  # fraction of position to close (SELL_*)
    msg: str = ""


# ──────────────────────────────────────────────
# MachineState (finite state machine)
# ──────────────────────────────────────────────
class MachineState(Enum):
    INIT = auto()          # belum qualify
    WATCHING = auto()      # qualify, nunggu pump
    PUMPED = auto()        # pump terdeteksi
    RETRACING = auto()     # retrace dari peak
    ABSORBED = auto()      # sell pressure terserap
    RECLAIMED = auto()     # price reclaim level
    ACTIVE = auto()        # punya posisi, manage TP/SL
    EXITED = auto()        # posisi tertutup
    DEAD = auto()          # token mati (death spiral / liquidity hilang)
    DISTRIBUTING = auto()  # Type-2 dip: volume tinggi + repeated rejection (AVOID — playbook)


# ──────────────────────────────────────────────
# PostPumpReclaimMachine — per-token state machine
# ──────────────────────────────────────────────
class PostPumpReclaimMachine:
    """Pure state machine untuk satu token.

    Panggil step(snapshot) setiap ada data baru.
    Mengembalikan list[Event] — events yang harus dieksekusi.
    """

    def __init__(self, token_address: str, config: TrenchesConfig):
        self.token = token_address
        self.cfg = config
        self.state = MachineState.INIT
        self.metrics = MachineMetrics()

        # rolling window
        self._snapshots: list[MarketSnapshot] = []
        self._baseline_price: float = 0.0   # price saat qualify
        self._peak_price: float = 0.0
        self._peak_ts: float = 0.0
        self._low_after_peak: float = math.inf  # lowest price selama retrace
        self._no_new_low_streak: int = 0
        self._reclaim_level: float = 0.0
        self._reclaim_streak: int = 0
        self._dead_bars: int = 0
        self._dist_bars: int = 0            # bar volume tinggi tanpa new low (distribution)
        self._absorb_vols: list[float] = []  # volume saat absorb bars (utk cek rebound reclaim)

        # entry state
        self._entries: list[float] = []      # entry prices
        self._avg_entry: float = 0.0
        self._total_eth: float = 0.0
        self._tp_tiers_used: set[int] = set()
        self._sl_triggered: bool = False
        self._time_stop_triggered: bool = False
        self._active_bars: int = 0
        self._pump_volume_avg: float = 0.0
        self._peak_holders: int | None = None  # holder count saat pump (wallet layer)

    # ── public API ──

    @property
    def is_active(self) -> bool:
        return self.state == MachineState.ACTIVE

    @property
    def is_terminal(self) -> bool:
        return self.state in (MachineState.EXITED, MachineState.DEAD, MachineState.DISTRIBUTING)

    def step(self, snap: MarketSnapshot) -> list[Event]:
        """Proses satu snapshot. Pure — tidak ada I/O."""
        events: list[Event] = []
        self._snapshots.append(snap)

        if self.is_terminal:
            return events

        # --- death spiral check (setiap state) ---
        check = self._check_death(snap, events)
        if check:
            return events

        # --- state transitions ---
        if self.state == MachineState.INIT:
            self._try_qualify(snap, events)
        elif self.state == MachineState.WATCHING:
            self._try_pump(snap, events)
        elif self.state == MachineState.PUMPED:
            self._try_retrace(snap, events)
        elif self.state == MachineState.RETRACING:
            self._try_absorb(snap, events)
        elif self.state == MachineState.ABSORBED:
            self._try_reclaim(snap, events)
        elif self.state == MachineState.RECLAIMED:
            self._try_entry(snap, events)
        elif self.state == MachineState.ACTIVE:
            self._manage_risk(snap, events)

        return events

    # ── internal transitions ──

    def _transition(self, new_state: MachineState, reason: str):
        old = self.state
        self.state = new_state
        self.metrics.transitions.append(f"{old.name} -> {new_state.name}: {reason}")

    def _check_death(self, snap: MarketSnapshot, events: list[Event]) -> bool:
        """Kembali True jika token mati (state -> DEAD).

        Token yang belum qualify (INIT) TIDAK bisa "mati" — dia cuma gak lolos.
        """
        if self.state == MachineState.INIT:
            return False

        was_active = self.state == MachineState.ACTIVE

        # liquidity == 0 = "tidak diketahui" (data historis candlefeed) — BUKAN mati.
        # Hanya trigger kalau nilainya positif (diketahui) dan di bawah ambang.
        if snap.liquidity_usd > 0 and snap.liquidity_usd < self.cfg.dead_liquidity_usd:
            self._transition(MachineState.DEAD, f"liquidity {snap.liquidity_usd:.0f} < {self.cfg.dead_liquidity_usd}")
            if was_active:
                events.append(Event(EventKind.SELL_FULL, snap.ts, snap.price_usd, msg="DEATH: liquidity gone"))
            return True
        if snap.volume_usd < self.cfg.dead_volume_usd:
            self._dead_bars += 1
            if self._dead_bars >= self.cfg.dead_volume_bars:
                self._transition(MachineState.DEAD, f"volume collapsed {self._dead_bars}x")
                if was_active:
                    events.append(Event(EventKind.SELL_FULL, snap.ts, snap.price_usd, msg="DEATH: volume collapse"))
                return True
        else:
            self._dead_bars = 0

        # death spiral — price terus turun > max drawdown
        if self._peak_price > 0:
            dd = (self._peak_price - snap.price_usd) / self._peak_price * 100
            if dd > self.cfg.max_drawdown_pct:
                self._transition(MachineState.DEAD, f"price drawdown {dd:.0f}% > {self.cfg.max_drawdown_pct}%")
                if was_active:
                    events.append(Event(EventKind.SELL_FULL, snap.ts, snap.price_usd, msg="DEATH: drawdown"))
                return True

        # holder collapse — playbook: "holders exit" = death spiral / distribusi.
        # Hanya aktif kalau data tersedia (Birdeye). Kalau holders turun drastis
        # dari peak pump -> DEAD (bukan dip sehat).
        if (self._peak_holders and snap.holders is not None
                and self._peak_holders > 0):
            drop = (self._peak_holders - snap.holders) / self._peak_holders * 100
            if drop > self.cfg.max_holder_drop_pct:
                self._transition(MachineState.DEAD,
                                 f"holders collapse {drop:.0f}% ({self._peak_holders}->{snap.holders})")
                if was_active:
                    events.append(Event(EventKind.SELL_FULL, snap.ts, snap.price_usd,
                                        msg="DEATH: holders collapse"))
                return True
        return False

    def _try_qualify(self, snap: MarketSnapshot, events: list[Event]):
        """INIT -> WATCHING (lolos gate: liquidity, volume, holders)."""
        # liquidity 0 = unknown (data historis) -> lewati gate liquidity
        if snap.liquidity_usd > 0 and snap.liquidity_usd < self.cfg.min_liquidity_usd:
            return
        if snap.volume_usd < self.cfg.min_volume_usd:
            return
        if self._snapshots and len(self._snapshots) > 1:
            age = snap.ts - self._snapshots[0].ts
            if age > self.cfg.max_token_age_s:
                return
        # Umur pool SESUNGGUHNYA (dari pool_created_at Gecko) — proxy umur data CSV
        # terbukti bocor: pool major (TRUMP $2.5B, umur 1.5 thn) lolos gate dan entry.
        if snap.pool_created_ts:
            pool_age_s = snap.ts - snap.pool_created_ts
            if pool_age_s > self.cfg.max_token_age_s * 3:  # trench lifecycle: 3x gate data
                self.metrics.notes.append(
                    f"skip: pool age {pool_age_s/86400:.0f}d > {self.cfg.max_token_age_s*3/86400:.0f}d (bukan trench)")
                return

        self._baseline_price = snap.price_usd
        self._peak_price = snap.price_usd
        self._transition(MachineState.WATCHING, "qualify gate passed")
        self.metrics.notes.append(f"baseline=${snap.price_usd:.4f} liq=${snap.liquidity_usd:.0f}")

    def _try_pump(self, snap: MarketSnapshot, events: list[Event]):
        """WATCHING -> PUMPED: price naik >= pump_pct, volume naik."""
        # Guard: baseline 0/invalid (state rusak / restore lama) → re-baseline, bukan crash
        if self._baseline_price <= 0:
            self._baseline_price = snap.price_usd
            return
        price_change = (snap.price_usd - self._baseline_price) / self._baseline_price * 100
        if price_change < self.cfg.pump_pct:
            return

        # volume check: MEDIAN volume sebelum pump (robust thd bar ramp yang
        # meng-inflate mean — pakai mean bikin gate 2x nyaris tak pernah lolos)
        pre_pump_vols = [s.volume_usd for s in self._snapshots[:-1]]
        if pre_pump_vols:
            pre_pump_vol = statistics.median(pre_pump_vols)
            if snap.volume_usd < pre_pump_vol * self.cfg.pump_volume_mult:
                return

        self._peak_price = snap.price_usd
        self._peak_ts = snap.ts
        self._pump_volume_avg = (pre_pump_vol + snap.volume_usd) / 2
        if snap.holders is not None:
            self._peak_holders = snap.holders
        self._transition(MachineState.PUMPED, f"pump {price_change:.0f}% -> ${snap.price_usd:.4f}")

    def _try_retrace(self, snap: MarketSnapshot, events: list[Event]):
        """PUMPED -> RETRACING: price turun >= retrace_pct dari peak."""
        if snap.price_usd >= self._peak_price:
            self._peak_price = snap.price_usd  # higher high
            return

        drawdown = (self._peak_price - snap.price_usd) / self._peak_price * 100
        if drawdown >= self.cfg.retrace_pct:
            self._low_after_peak = snap.price_usd
            self._transition(MachineState.RETRACING, f"retrace {drawdown:.0f}% -> ${snap.price_usd:.4f}")

    def _try_absorb(self, snap: MarketSnapshot, events: list[Event]):
        """RETRACING -> ABSORBED: tidak ada new low, volume kontrak.

        Playbook: kalau no-new-low TAPI volume TIDAK kontraksi (tetap tinggi)
        = DISTRIBUTION (Type-2 dip) — repeated rejection, AVOID.
        """
        # update low
        if snap.price_usd < self._low_after_peak:
            self._low_after_peak = snap.price_usd
            self._no_new_low_streak = 0
            self._dist_bars = 0
            self.metrics.new_low_count += 1
            self._transition(MachineState.RETRACING, f"new low ${snap.price_usd:.4f} (streak reset)")
            return

        # no new low → increment streak
        self._no_new_low_streak += 1
        self._absorb_vols.append(snap.volume_usd)

        # volume contracting check
        vol_ratio = snap.volume_usd / max(self._pump_volume_avg, 1)
        volume_ok = vol_ratio <= self.cfg.volume_contract_mult

        if self._no_new_low_streak >= self.cfg.absorb_bars and volume_ok:
            self._reclaim_level = self._baseline_price
            self._transition(MachineState.ABSORBED,
                             f"no new low {self._no_new_low_streak}x, vol ratio {vol_ratio:.2f}")
            return

        # DISTRIBUTION: sudah absorb_bars tanpa new low TAPI volume tetap tinggi
        # (volume tidak kontraksi) = repeated rejection / distribusi — skip entry.
        if (not volume_ok and self._no_new_low_streak >= self.cfg.absorb_bars):
            self._dist_bars += 1
            if self._dist_bars >= self.cfg.dist_reject_bars:
                self._transition(MachineState.DISTRIBUTING,
                                 f"distribution: no new low {self._no_new_low_streak}x "
                                 f"tapi vol {vol_ratio:.2f}x tinggi (repeated rejection)")
                self.metrics.notes.append(
                    f"DISTRIBUTION detected: vol_ratio={vol_ratio:.2f} no_new_low={self._no_new_low_streak}")

    def _try_reclaim(self, snap: MarketSnapshot, events: list[Event]):
        """ABSORBED -> RECLAIMED: price reclaim dengan volume rebound.

        Playbook: reclaim harus = breakout dengan volume naik (bukan sekadar
        menyentuh level). Tambahan: reclaim harus di atas baseline + buffer.
        """
        # reclaim level harus di atas baseline + buffer (bukan sekadar sentuh)
        target = self._reclaim_level * (1 + self.cfg.reclaim_buffer_pct / 100)

        # volume rebound: reclaim perlu volume > median volume absorb
        vol_ok = True
        if self._absorb_vols:
            vol_ok = snap.volume_usd > statistics.median(self._absorb_vols) * self.cfg.reclaim_volume_mult

        if snap.price_usd >= target and vol_ok:
            self._reclaim_streak += 1
            if self._reclaim_streak >= self.cfg.reclaim_confirm_bars:
                self._transition(MachineState.RECLAIMED,
                                 f"reclaim ${snap.price_usd:.4f} >= ${target:.4f} (vol reb ${vol_ok})")
                events.append(Event(EventKind.NOTE, snap.ts, snap.price_usd,
                                    label="RECLAIM", msg=f"reclaim at ${snap.price_usd:.4f}"))
        else:
            self._reclaim_streak = 0

    def _try_entry(self, snap: MarketSnapshot, events: list[Event]):
        """RECLAIMED -> ACTIVE: ENTRY_1 (reclaim confirmation), tapi lewat risk checklist dulu.

        Playbook bab 15: sebelum buy, token harus lolos checklist. Kalau
        skor < min_checklist_score -> jangan paksa entry (tetap WATCHING/ABSORBED).
        Wallet layer (bab 9-10): kalau data tersedia dan jelek -> HARD BLOCK.
        """
        if len(self._entries) == 0:
            score, reasons = self._risk_checklist(snap)
            wallet_blocked = self._wallet_blocked(snap, reasons)
            gmgn_blocked = self._gmgn_blocked(snap, reasons)
            self.metrics.notes.append(
                f"CHECKLIST score={score}/4 ({','.join(reasons) or 'none'})"
                + (" WALLET-BLOCKED" if wallet_blocked else "")
                + (" GMGN-BLOCKED" if gmgn_blocked else ""))
            if wallet_blocked or gmgn_blocked or score < self.cfg.min_checklist_score:
                self._transition(MachineState.ABSORBED,
                                 f"risk filter gagal (score {score}/4, wallet={wallet_blocked}, "
                                 f"gmgn={gmgn_blocked}) — skip entry")
                return
            self._entry_tranche(1, snap, events)
            self._transition(MachineState.ACTIVE, f"entry 1 — managing TP/SL (checklist {score}/4)")

    def _wallet_blocked(self, snap: MarketSnapshot, reasons: list[str]) -> bool:
        """Hard gate wallet layer: hanya aktif kalau data tersedia (Birdeye).

        - holders < min_holders        -> BLOCK (supply terlalu terkonsentrasi)
        - top10_concentration > max    -> BLOCK (top-10 kuasai supply)
        Kalau data None (belum ada API key) -> TIDAK block (gate dilewati).
        """
        blocked = False
        if snap.holders is not None and snap.holders < self.cfg.min_holders:
            blocked = True
        if snap.top10_concentration is not None and snap.top10_concentration > self.cfg.max_top10_concentration_pct:
            blocked = True
        return blocked

    def _gmgn_blocked(self, snap: MarketSnapshot, reasons: list[str]) -> bool:
        """GMGN security hard-stop (docs): discard token kalau trigger.

        Data di-supply dari luar (scan) sbg dict di snap.gmgn_security.
        Field None / dict None -> gate di-lewati (TIDAK block).
        """
        g = snap.gmgn_security
        if not g:
            return False
        blocked = False
        # honeypot
        if g.get("is_honeypot") is True:
            blocked = True
            reasons.append("honeypot")
        # rug_ratio
        if g.get("rug_ratio") is not None and g["rug_ratio"] > self.cfg.gmgn_max_rug_ratio:
            blocked = True
            reasons.append(f"rug={g['rug_ratio']:.2f}")
        # sell_tax
        if g.get("sell_tax") is not None and g["sell_tax"] > self.cfg.gmgn_max_sell_tax:
            blocked = True
            reasons.append(f"sell_tax={g['sell_tax']:.2f}")
        # top10_holder_rate
        if g.get("top10_holder_rate") is not None and g["top10_holder_rate"] > self.cfg.gmgn_max_top10_rate:
            blocked = True
            reasons.append(f"top10={g['top10_holder_rate']:.2f}")
        # renounced (SOL) — false = creator bisa mint/freeze = block
        if g.get("renounced_mint") is False:
            blocked = True
            reasons.append("not_renounced_mint")
        if g.get("renounced_freeze") is False:
            blocked = True
            reasons.append("not_renounced_freeze")
        # bundler / insider — hanya blokir kalau ambang diaktifkan (< 1.0)
        if g.get("bundler_rate") is not None and self.cfg.gmgn_max_bundler_rate < 1.0 \
                and g["bundler_rate"] > self.cfg.gmgn_max_bundler_rate:
            blocked = True
            reasons.append(f"bundler={g['bundler_rate']:.2f}")
        if g.get("rat_trader_rate") is not None and self.cfg.gmgn_max_insider_rate < 1.0 \
                and g["rat_trader_rate"] > self.cfg.gmgn_max_insider_rate:
            blocked = True
            reasons.append(f"insider={g['rat_trader_rate']:.2f}")
        return blocked

    def _risk_checklist(self, snap: MarketSnapshot) -> tuple[int, list[str]]:
        """Risk filter (playbook bab 15) — item yang bisa diverifikasi dari OHLCV + liquidity.

        Item:
        1. Liquidity acceptable (jika diketahui; 0 = unknown -> netral/gagal)
        2. Volume rebound (reclaim volume > median absorb * reclaim_volume_mult)
        3. Price di atas reclaim + buffer (structure)
        4. Drawdown dari peak belum ekstrem (< max_drawdown_pct)
        5. (wallet) holders >= min_holders — hanya jika data tersedia (Birdeye)
        6. (wallet) top-10 concentration <= max — hanya jika data tersedia
        Wallet layer (top-10, dev, bundle) butuh Birdeye — kalau data None,
        item 5-6 dilewati dan TIDAK memblokir entry.
        """
        reasons: list[str] = []
        score = 0

        # 1. liquidity
        if snap.liquidity_usd <= 0:
            reasons.append("liq=unknown")  # data historis tidak punya liquidity
        elif snap.liquidity_usd >= self.cfg.min_liquidity_usd:
            score += 1
            reasons.append("liq_ok")
        else:
            reasons.append(f"liq={snap.liquidity_usd:.0f}")

        # 2. volume rebound
        if self._absorb_vols:
            if snap.volume_usd > statistics.median(self._absorb_vols) * self.cfg.reclaim_volume_mult:
                score += 1
                reasons.append("vol_rebound")
            else:
                reasons.append("vol_lemah")

        # 3. price structure (di atas baseline + buffer)
        target = self._reclaim_level * (1 + self.cfg.reclaim_buffer_pct / 100)
        if snap.price_usd >= target:
            score += 1
            reasons.append("reclaim_ok")
        else:
            reasons.append("blm_reclaim")

        # 4. drawdown belum ekstrem
        if self._peak_price > 0:
            dd = (self._peak_price - snap.price_usd) / self._peak_price * 100
            if dd < self.cfg.max_drawdown_pct:
                score += 1
                reasons.append(f"dd_{dd:.0f}%")
            else:
                reasons.append(f"dd_{dd:.0f}%")

        # 5. holders (wallet layer — hanya jika data tersedia)
        if snap.holders is not None:
            if snap.holders >= self.cfg.min_holders:
                score += 1
                reasons.append(f"holders={snap.holders}")
            else:
                reasons.append(f"holders={snap.holders}<{self.cfg.min_holders}")
        else:
            reasons.append("holders=na")

        # 6. top-10 concentration (wallet layer — hanya jika data tersedia)
        if snap.top10_concentration is not None:
            if snap.top10_concentration <= self.cfg.max_top10_concentration_pct:
                score += 1
                reasons.append(f"top10={snap.top10_concentration:.0f}%")
            else:
                reasons.append(f"top10={snap.top10_concentration:.0f}%>")
        else:
            reasons.append("top10=na")

        return score, reasons

    def _try_additional_entry(self, snap: MarketSnapshot, events: list[Event]):
        """Di state ACTIVE: tambah posisi kalau setup muncul.

        ENTRY_2 (retest) — pullback ke retest level lalu bounce.
        ENTRY_3 (momentum expansion) — new high di atas peak pump.
        Opsional: kalau gak muncul, posisi tetap dikelola TP/SL.
        """
        if len(self._entries) >= 3:
            return

        if len(self._entries) == 1:
            # ENTRY_2: retest level = level reclaim / entry 1 (mana yang lebih tinggi)
            retest_level = max(self._reclaim_level, self._entries[0])
            diff_pct = abs(snap.price_usd - retest_level) / retest_level * 100
            if diff_pct <= self.cfg.retest_range_pct and self._detect_bounce(snap):
                self._entry_tranche(2, snap, events)
            return

        if len(self._entries) == 2 and self.cfg.entry3_new_high:
            # ENTRY_3: price > peak pump (new high)
            if snap.price_usd > self._peak_price:
                self._entry_tranche(3, snap, events)

    def _detect_bounce(self, snap: MarketSnapshot) -> bool:
        """Deteksi bounce sederhana: price naik dari terendah 2 snapshots terakhir."""
        if len(self._snapshots) < 3:
            return False
        recent = self._snapshots[-3:]
        low_idx = min(range(len(recent)), key=lambda i: recent[i].price_usd)
        if low_idx == len(recent) - 2:  # low di bar sebelumnya
            return recent[-1].price_usd > recent[-2].price_usd
        return False

    def _entry_tranche(self, n: int, snap: MarketSnapshot, events: list[Event]):
        """Tambahkan entry tranche."""
        self._entries.append(snap.price_usd)
        self._avg_entry = sum(self._entries) / len(self._entries)
        events.append(Event(EventKind.BUY_TRANCHE, snap.ts, snap.price_usd,
                            tranche=n, close_frac=self.cfg.alloc_frac[n - 1],
                            msg=f"ENTRY_{n} @ ${snap.price_usd:.4f}"))
        self.metrics.notes.append(f"ENTRY_{n} @ ${snap.price_usd:.4f}")

    # ── risk management (ACTIVE state) ──

    def _manage_risk(self, snap: MarketSnapshot, events: list[Event]):
        """Entry tambahan dulu, lalu TP/SL/time-stop loop-guarded."""
        self._try_additional_entry(snap, events)

        # stop loss (loop guard: sekali per cycle)
        if not self._sl_triggered:
            dd = (self._avg_entry - snap.price_usd) / self._avg_entry * 100
            if dd > self.cfg.sl_pct:
                self._sl_triggered = True
                events.append(Event(EventKind.SELL_SL, snap.ts, snap.price_usd,
                                    close_frac=1.0, msg=f"SL @ ${snap.price_usd:.4f} (dd {dd:.0f}%)"))
                self._exit()
                return

        # TP tiers (loop guard: setiap tier sekali)
        gain = (snap.price_usd - self._avg_entry) / self._avg_entry * 100
        for tier, pct, frac in [
            (1, self.cfg.tp1_pct, self.cfg.tp1_close_frac),
            (2, self.cfg.tp2_pct, self.cfg.tp2_close_frac),
            (3, self.cfg.tp3_pct, 1.0),
        ]:
            if tier not in self._tp_tiers_used and gain >= pct:
                self._tp_tiers_used.add(tier)
                events.append(Event(EventKind.SELL_TP, snap.ts, snap.price_usd,
                                    close_frac=frac, msg=f"TP_{tier} @ ${snap.price_usd:.4f} (+{gain:.0f}%)"))
                if tier == 3:
                    self._exit()
                    return

        # time stop (loop guard: sekali)
        if not self._time_stop_triggered:
            self._active_bars += 1
            if self._active_bars >= self.cfg.max_holding_polls:
                self._time_stop_triggered = True
                events.append(Event(EventKind.SELL_TIME, snap.ts, snap.price_usd,
                                    close_frac=1.0, msg=f"TIME STOP @ ${snap.price_usd:.4f}"))
                self._exit()

    def _exit(self):
        self._transition(MachineState.EXITED, "position closed")