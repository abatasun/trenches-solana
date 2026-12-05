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
    entry_usd: float = 0.0           # [K104] size posisi ($) — basis usd/outcome semua jalur exit
    exit_on_flip: bool = False       # [K138] posisi warisan B: exit penuh di bar pertama pasca-handover ke C
    entry_ctx: dict = field(default_factory=dict)  # K99 (14/10): snapshot ctx SAAT ENTRY
    #   (mcap/vol_ratio/retrace/absorb/lower_high/holders_delta) — dibawa ke baris SELL
    #   supaya studi exit punya kondisi entry tanpa look-ahead. Kosong = lane tidak
    #   menghitungnya saat entry (jujur kosong, BUKAN diisi nilai exit).
    last_bar_ts: float = 0.0         # FIX 07/10: ts bar 4h terakhir yg SUDAH dihitung (anti hitung-per-sweep)
    tier_trail_pinned: bool = False  # [K131 04/11] trail diset per-tier saat entry (mcap>=ambang)
    #   True = refresh_lane_trail TIDAK menimpa trail_pct ini dgn cfg lane (posisi
    #   K131 tetap rapat walau restore/ganti regime). Posisi lama (field False/absen
    #   di state json) = perilaku K-P3 penuh: trail disamakan ke cfg lane.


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

    def _tick_bar(self, bar) -> None:
        """FIX 07/10 — counter `bars` naik HANYA saat bar 4h BARU.

        Sebelumnya `e.bars += 1` tiap cycle, sementara engine menyuap bar
        tertutup TERAKHIR setiap cycle (engine.py:2011) → `bars` = jumlah
        sweep (~2x bar 4h) → horizon time-stop `84 bar` nyata 5,5 hari
        (maksud 14) & bergantung jumlah token (non-deterministik).
        `last_bar_ts` ikut ter-persist via asdict(OpenPosition)."""
        e = self.pos
        if e is None:
            return
        ts = getattr(bar, "ts", None)
        if ts and float(ts) != float(e.last_bar_ts or 0.0):
            e.bars += 1
            e.last_bar_ts = float(ts)

    def _new_bar(self, bar, key: str = "gate") -> bool:
        """FIX B2 07/10 — True HANYA sekali per bar 4h BARU (bucket ts berubah).

        Gate konfirmasi ("absorb n bar" / "demand bertahan n bar") dulu naik tiap
        SWEEP: engine menyuap bar tertutup TERAKHIR tiap cycle (engine.py:2011) →
        n "bar" nyata ~n/2,5 jam & bergantung jumlah token (sweep ≈60 mnt).
        Sengaja +1 per bar yang DIAMATI (bukan selisih bucket): kalau feed
        bolong, gate tidak "diam-diam" lulus tanpa data."""
        ts = getattr(bar, "ts", None)
        if not ts:
            return False
        try:
            ts = float(ts)
        except Exception:
            return False
        d = self.__dict__.setdefault("_gate_ts", {})
        if ts == float(d.get(key, 0.0) or 0.0):
            return False
        d[key] = ts
        return True

    def _is_timeout(self, bar) -> bool:
        """Time-stop: `bars >= max_bars` ATAU hard-cap jam dinding (max_bars x 4j)
        dihitung dari ts BAR (bukan time.time()) → aman utk replay/backtest dan
        tetap berlaku saat jendela kline bolong (bars tidak maju)."""
        e = self.pos
        if e is None:
            return False
        if e.bars >= e.max_bars:
            return True
        try:
            if e.max_bars and e.ts and (float(bar.ts) - float(e.ts)) >= e.max_bars * 14400:
                return True
        except Exception:
            pass
        return False

    def _exit(self, bar, px: float, msg: str) -> Event:
        e = self.pos
        outcome = px / e.price - 1
        # [K104] basis sizing = entry_usd (tier per mcap) saat ada; fallback capital
        _basis = float(getattr(e, "entry_usd", 0.0) or 0.0) or float(self.capital)
        pnl = _basis * outcome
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
        self._tick_bar(bar)
        self._update_mfe(bar)
        if bar.low <= e.sl_px:
            return self._exit(bar, e.sl_px, f"SL {e.sl_px:.6f}")
        if self._is_timeout(bar):
            return self._exit(bar, bar.close, f"timeout {e.max_bars} bar")
        return None


# ---------- K-P3 (13/10): trail terkini per lane dari cfg ----------
_LANE_TRAIL_ATTR = {"D_MIGRATED": "d_trail_pct", "B_MOMENTUM": "mom_trail_pct",
                    "C_POSTPUMP": "c_trail_pct"}


def lane_trail_pct(cfg, regime: str) -> float | None:
    """Trail (%) yang BERLAKU untuk lane menurut cfg — BUKAN nilai beku saat entry.

    K-P3 13/10: posisi hasil restore/exit-only dulu memakai `trail_pct` yang tersimpan
    di state (0,20 era awal / 0,15 era P2) sehingga dua jalur exit TIDAK sinkron —
    jalur bar 4 jam memakai cfg, sedangkan watcher K85 (intra-bar, 180 s) memakai
    nilai beku itu. Akibatnya hasil A/B trail 10% tak pernah benar-benar berlaku
    pada posisi yang sedang berjalan. Return persen (mis. 10.0) atau None bila lane
    tidak memakai trailing.

    [PRE-REGISTER 25/11] `d_trail8_promoted=True` → lane D memakai trail 8%
    (promosi TR8 shadow-exit; bukti & kriteria terkunci di
    docs/preregister_tr8_lane_d_2511.md). Rollback: flag False + restart.
    """
    attr = _LANE_TRAIL_ATTR.get(str(regime or "").upper())
    if not attr:
        return None
    try:
        v = getattr(cfg, attr, None)
        if (str(regime or "").upper() == "D_MIGRATED"
                and bool(getattr(cfg, "d_trail8_promoted", False))):
            return 8.0
        return float(v) if v else None
    except Exception:
        return None


def refresh_lane_trail(cfg, pos, regime: str) -> bool:
    """Samakan `pos.trail_pct` dgn cfg lane. True bila nilai berubah.

    Dipakai engine saat restore/handover posisi berjalan. Hanya menyentuh
    `trail_pct` (sl_px/tp_px/trail_peak/peak-tracking TIDAK diubah). Idempoten.

    [K131 04/11] Posisi ber-flag `tier_trail_pinned=True` (trail per-tier K131
    saat entry, mcap >= ambang) TIDAK ditimpa — trail rapat 8% itu bagian dari
    keputusan entry, bukan sisa era lama. Posisi lama (pin False) tetap
    mengikuti K-P3: disamakan ke cfg lane.
    """
    if pos is None:
        return False
    if bool(getattr(pos, "tier_trail_pinned", False)):
        return False
    pct = lane_trail_pct(cfg, regime)
    if pct is None:
        return False
    new = pct / 100.0
    old = getattr(pos, "trail_pct", None)
    if old is not None:
        try:
            if abs(float(old) - new) < 1e-12:
                return False
        except Exception:
            pass
    pos.trail_pct = new
    return True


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
        self._tick_bar(bar)
        self._update_mfe(bar)
        # [K138 04/11] exit-on-flip B→C: posisi warisan B di-exit penuh di bar
        # PERTAMA pasca-handover (fill = harga observasi bar close). Bukti OOS
        # _probe_bflip_0411.py: delta +$1.199, menang 16/22, dua half positif.
        # Dievaluasi SEBELUM cut-loss/trailing/SL/TP (bar pertama = momen flip).
        if (getattr(e, "exit_on_flip", False)
                and getattr(self.cfg, "b_exit_on_flip", False)):
            ev = self._exit(bar, bar.close, "exit-on-flip B→C (param asal) — K138")
            self.pos = None
            return ev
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
            # K-P4 (13/10): trigger INTRA-BAR (`bar.low <= trail_px`) dengan fill DI LEVEL
            # trail — konsisten dengan SL (`low <= sl_px` → sl_px). Semantik lama
            # (`bar.close < trail_px`, fill bar close) menunda exit sampai bar 4 jam TUTUP.
            # URUTAN PENTING: level dihitung dari peak SEBELUM bar ini, cek, BARU perbarui
            # peak. Kalau peak bar ini dipakai lebih dulu, level bisa berasal dari high bar
            # yang sama dengan low yang menembusnya → urutan intra-bar ambigu & optimistis.
            # Bukti A/B path-sama (tools/trail_ab_replay.py, freeze _replay_freeze_konsol13.json,
            # split OOS 01/10, `--order check-first`, trail 10%, envelope SL -20%/TP +40%, n=174):
            #   fill close: ALL −$13.936,2 (Sep −10.690,1 / Okt −3.246,1)
            #   fill level: ALL  +$1.428,9 (Sep   −487,8 / Okt +1.916,8) → Δ +$15.365,1
            #   per lane Okt: D_MIGRATED −$2.254,1 → +$1.697,4 ; Sep C_POSTPUMP −$8.841,2 → +$984,7
            # Laporan: logs/archive/oos_ab_test_wr_pf_20261013.md
            # Catatan: 'level' = batas optimis nol-latensi; di live harga jurnal tetap
            # ditimpa harga LIVE asli (K13b) + watcher K85 (180 s) sebagai jalur real-time.
            trail_px = e.trail_peak * (1 - e.trail_pct)
            if e.bars >= 1 and bar.low <= trail_px:
                return self._exit(bar, trail_px,
                                  f"trailing {e.trail_pct*100:.0f}% dari peak (exit-only)")
            if bar.high > e.trail_peak:
                e.trail_peak = bar.high
        if bar.low <= e.sl_px:
            return self._exit(bar, e.sl_px, f"SL (exit-only)")
        if e.tp_px is not None and bar.high >= e.tp_px:
            return self._exit(bar, e.tp_px, "TP (exit-only)")
        if self._is_timeout(bar):
            return self._exit(bar, bar.close, f"timeout {e.max_bars} bar (exit-only)")
        return None
