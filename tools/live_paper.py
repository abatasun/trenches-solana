"""Live Paper Runner — jalankan Post-Pump Reclaim secara kontinu (PAPER ONLY).

Alur per siklus (poll):
  1. Fetch trending pools Solana (GeckoTerminal)
  2. Untuk tiap pool: update OHLCV cache (fetch fresh kalau belum ada)
  3. Step state machine per pool (PostPumpReclaimMachine)
  4. Saat entry: cek wallet layer (Birdeye) + GMGN security — kalau blocked, skip
  5. Eksekusi paper trade (PaperExecutor) + simpan journal CSV
  6. (Opsional) kirim alert Telegram

⚠️ PAPER ONLY — tidak ada order sungguhan. Jangan set mode live.
Rate limit Gecko ~10/min -> throttle internal antar panggilan.
State per pool disimpan di logs/live_state/<pool>.json — bisa restart aman.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import statistics
import sys
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from trenches.config import TrenchesConfig
from trenches.machine import PostPumpReclaimMachine, MachineState, EventKind, MarketSnapshot
from trenches.paper import PaperExecutor, CostModel
from trenches.candlefeed import load_ohlcv_csv
from trenches.data import (
    _http_json, DataSourceError, RateLimitError,
    gecko_pool_snapshot, gecko_pool_token_address,
    birdeye_token_overview, birdeye_top10_concentration,
)
from trenches.gmgn import gmgn_security

ROOT = Path(__file__).resolve().parent.parent
SLEEP_S = 6.0  # antar panggilan API (rate limit ~10/min)

# Direktori per-network (solana -> data/pools, robinhood -> data/rh_pools, dst)
def _pools_dir(network: str = "solana") -> Path:
    if network == "solana":
        return ROOT / "data" / "pools"
    return ROOT / "data" / f"{network}_pools"

def _state_dir(network: str = "solana") -> Path:
    if network == "solana":
        return ROOT / "logs" / "live_state"
    return ROOT / "logs" / f"live_state_{network}"

def _journal_csv(network: str = "solana") -> Path:
    if network == "solana":
        return ROOT / "logs" / "live_journal.csv"
    return ROOT / "logs" / f"live_journal_{network}.csv"


def _sleep():
    # Live runner hanya fetch 1 snapshot per pool per cycle (cache OHLCV dari
    # collect). Gecko free tier = 30 req/menit PER IP — dua runner (SOL+RH) +
    # collect berbagi kuota. 4s terbukti masih kurang (429 kaskade 13:05-13:20,
    # processed=0): 6s x 2 runner = 20 req/mnt + near-entry/collect headroom.
    time.sleep(6.0)


def _fetch_ohlcv(cfg: TrenchesConfig, pool: str) -> list[MarketSnapshot]:
    """Ambil OHLCV historis pool. HANYA dari cache data/<net>_pools/<pool>.csv.

    Kalau belum ada cache -> return [] (skip). JANGAN fetch fresh di sini —
    rate limit Gecko ~10/min tidak cukup untuk fetch 20 pool tiap cycle.
    Populate cache via tools/collect.py (dengan filter kandidat reclaim).
    """
    csv_path = _pools_dir(cfg.network) / f"{pool}.csv"
    if csv_path.exists():
        return load_ohlcv_csv(csv_path)
    return []


def _wallet_data(cfg: TrenchesConfig, pool: str) -> dict:
    """Wallet layer (Birdeye). Tanpa key -> {} (gate dilewati)."""
    if not os.environ.get("BIRDEYE_API_KEY"):
        return {}
    try:
        token = gecko_pool_token_address(cfg, pool, network=cfg.network)
        _sleep()
        if not token:
            return {}
        ov = birdeye_token_overview(cfg, token)
        _sleep()
        top10 = birdeye_top10_concentration(cfg, token)
        _sleep()
        return {"holders": ov.holders, "top10_concentration": top10}
    except (DataSourceError, RateLimitError):
        return {}


def _gmgn_data(cfg: TrenchesConfig, pool: str) -> dict | None:
    """GMGN security. Aktif kalau key ada (env var ATAU config gmgn-cli)."""
    gmgn_config = Path.home() / ".config" / "gmgn" / ".env"
    if not os.environ.get("GMGN_API_KEY") and not gmgn_config.exists():
        return None
    try:
        token = gecko_pool_token_address(cfg, pool, network=cfg.network)
        _sleep()
        if not token:
            return None
        s = gmgn_security(token)
        _sleep()
        return {
            "is_honeypot": s.is_honeypot,
            "rug_ratio": s.rug_ratio,
            "sell_tax": s.sell_tax,
            "top10_holder_rate": s.top10_holder_rate,
            "renounced_mint": s.renounced_mint,
            "renounced_freeze": s.renounced_freeze,
            "smart_degen_count": s.smart_degen_count,
            "bundler_rate": s.bundler_rate,
            "rat_trader_rate": s.rat_trader_rate,
        }
    except (DataSourceError, RateLimitError):
        return None


def _smartmoney_signal(cfg: TrenchesConfig, token_address: str,
                       cache: dict, feed_ts: float, window_s: int = 3600) -> int | None:
    """Jumlah buy smart money untuk token ini dalam window (default 1 jam).

    cache: dict token_addr -> {buys, last_ts}. None kalau tidak ada data
    (signal tidak tersedia — bukan blokir).
    """
    if not token_address:
        return None
    key = token_address.lower()
    info = cache.get(key)
    if not info:
        return None
    # hanya hitung buy yang terjadi dalam window dari feed terakhir
    buys = info.get("buys", 0)
    return buys


def _lads_score(machine, snap_now, smart_money_buys: int | None,
                wallet_matches: int = 0, wallet_consistent: int = 0) -> float | None:
    """Liquidity Absorption Divergence Score (konsep mage).

    score = demand*0.30 + liquidity_growth*0.20 + smart_wallet*0.20
            + runner_history*0.15 - price_response*0.15

    Semakin KECIL price_response terhadap modal yang masuk -> semakin kuat
    sinyal absorpsi (re-accumulation).

    Observasional — tidak mengubah keputusan. None kalau data kurang.
    """
    try:
        snaps = machine._snapshots
        if not snaps or len(snaps) < 2:
            return None
        # demand: rasio volume bar terakhir vs median volume (naik = demand)
        vols = [float(s.volume_usd or 0) for s in snaps[-8:]]
        vols = [v for v in vols if v > 0]
        if not vols:
            return None
        med_vol = float(statistics.median(vols)) or 1
        demand = min(1.0, sum(vols) / (med_vol * len(vols)))  # ~1 jika flat, >1 jika naik

        # liquidity_growth: liq terakhir vs liq awal (0-1)
        liq0 = float(snaps[0].liquidity_usd or 0)
        liq1 = float(snap_now.liquidity_usd or 0)
        liquidity_growth = min(1.0, (liq1 - liq0) / (liq0 or 1)) if liq0 > 0 else 0.5
        liquidity_growth = max(0.0, liquidity_growth)

        # smart_wallet: 0-1 dari signal (ada buy smart money / wallet verified)
        smart_wallet = min(1.0, ((smart_money_buys or 0) > 0) * 0.5 +
                           (wallet_consistent > 0) * 0.3 + (wallet_matches > 0) * 0.2)

        # runner_history: pernah pump berapa (0-1)
        pump_pct = getattr(machine, "_peak_pct", 0) or 0
        runner_history = min(1.0, pump_pct / 2.0)  # pump 200%+ -> 1.0

        # price_response: pergerakan harga 8 bar terakhir (0-1, kecil = absorpsi)
        prices = [float(s.price_usd or 0) for s in snaps[-8:] if s.price_usd]
        if len(prices) >= 2:
            pr = abs(prices[-1] - prices[0]) / (prices[0] or 1)
        else:
            pr = 0
        price_response = min(1.0, pr * 5.0)  # +20% -> 1.0

        score = (demand * 0.30 + liquidity_growth * 0.20 + smart_wallet * 0.20 +
                 runner_history * 0.15 - price_response * 0.15)
        return round(score, 3)
    except Exception:
        return None


def _refresh_smartmoney(runner, chain: str = "sol"):
    """Fetch smartmoney feed sekali & cache buy events per token address.

    Dipanggil 1x per cycle (bukan per pool) untuk hemat API.
    """
    import time as _t
    try:
        from trenches.gmgn import gmgn_smartmoney_feed
        trades = gmgn_smartmoney_feed(chain=chain)
        now = _t.time()
        if trades:
            runner._smartmoney_cache = {}
            for t in trades:
                if t.side != "buy" or not t.token_address:
                    continue
                key = t.token_address.lower()
                if key not in runner._smartmoney_cache:
                    runner._smartmoney_cache[key] = {"buys": 0, "last_ts": t.timestamp}
                runner._smartmoney_cache[key]["buys"] += 1
            runner._smartmoney_ts = now
            print(f"  [smartmoney] {len(runner._smartmoney_cache)} token dibeli smart money")
    except Exception:
        pass


class LivePaperRunner:
    """Loop kontinu paper trading."""

    def __init__(self, cfg: TrenchesConfig, interval_s: float = 900.0,
                 max_pools: int = 20, telegram_token: str | None = None,
                 telegram_chat: str | None = None):
        self.cfg = cfg
        self.interval_s = interval_s
        self.max_pools = max_pools
        self.telegram_token = telegram_token
        self.telegram_chat = telegram_chat
        self.executor = PaperExecutor(cfg)
        self.machines: dict[str, PostPumpReclaimMachine] = {}
        self._smartmoney_cache: dict[str, dict] = {}  # token_addr -> {buys, last_ts}
        self._smartmoney_ts = 0.0  # kapan terakhir fetch feed
        self._rate_limited: set[str] = set()  # pool yang kena 429 cycle lalu
        self._rr_cursor = 0  # rotasi round-robin pool WATCHING
        # Direktori per-network (attribute instance — bukan global)
        self.state_dir = _state_dir(cfg.network)
        self.journal_csv = _journal_csv(cfg.network)
        self.pools_dir = _pools_dir(cfg.network)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.journal_csv.parent.mkdir(parents=True, exist_ok=True)
        self._init_journal()
        self._load_states()

    # ── persistence ──

    def _init_journal(self):
        if not self.journal_csv.exists():
            with open(self.journal_csv, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["ts", "token", "kind", "price", "usd", "units", "msg"])

    def _load_states(self):
        """Recover state machine + posisi dari disk (restart aman).

        Dulu: hanya restore kalau data.get("position") — tapi _save_state tidak
        pernah menulis field itu, jadi TIDAK ADA yang pernah di-restore dan
        semua posisi paper hilang setiap restart (warm-up replay menghasilkan
        state yang berbeda dari live). Sekarang: restore machine + posisi.
        """
        for path in self.state_dir.glob("*.json"):
            pool = path.stem
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                machine = PostPumpReclaimMachine(pool, self.cfg)
                # Seed flag dulu supaya warm-up replay tidak diulang
                if not data.get("seeded"):
                    continue
                machine.state = MachineState[data.get("state", "INIT")]
                machine._entries = list(data.get("entries") or [])
                machine._avg_entry = float(data.get("avg_entry") or 0.0)
                machine._baseline_price = float(data.get("baseline_price") or 0.0)
                machine._peak_price = float(data.get("peak_price") or 0.0)
                machine._peak_ts = float(data.get("peak_ts") or 0.0)
                low = data.get("low_after_peak")
                machine._low_after_peak = float(low) if low is not None else math.inf
                machine._no_new_low_streak = int(data.get("no_new_low_streak") or 0)
                machine._reclaim_level = float(data.get("reclaim_level") or 0.0)
                machine._reclaim_streak = int(data.get("reclaim_streak") or 0)
                machine._dead_bars = int(data.get("dead_bars") or 0)
                machine._dist_bars = int(data.get("dist_bars") or 0)
                machine._active_bars = int(data.get("active_bars") or 0)
                machine._tp_tiers_used = set(data.get("tp_tiers_used") or [])
                machine._sl_triggered = bool(data.get("sl_triggered"))
                machine._time_stop_triggered = bool(data.get("time_stop_triggered"))
                self.machines[pool] = machine
                # Restore posisi executor + capital
                pos_d = data.get("position")
                if pos_d:
                    from trenches.paper import PaperPosition
                    self.executor.positions[pool] = PaperPosition(
                        token=pool,
                        cost_usd=float(pos_d.get("cost_usd") or 0.0),
                        units=float(pos_d.get("units") or 0.0),
                        avg_entry=float(pos_d.get("avg_entry") or 0.0),
                        entries=[tuple(e) for e in (pos_d.get("entries") or [])],
                    )
                    cap = data.get("capital")
                    if cap is not None:
                        self.executor.capital = float(cap)
            except Exception as e:
                print(f"  [state] gagal restore {pool[:12]}: {e}")

    def _was_seeded(self, pool: str) -> bool:
        """True kalau state pool sudah pernah disimpan (history sudah di-replay)."""
        return (self.state_dir / f"{pool}.json").exists()

    def _save_state(self, pool: str, machine: PostPumpReclaimMachine):
        self.state_dir.mkdir(parents=True, exist_ok=True)
        path = self.state_dir / f"{pool}.json"
        # Simpan state machine + posisi executor lengkap — restart harus bisa
        # mengembalikan posisi open (dulu: field "position" tidak pernah ditulis
        # dan _load_states mensyaratkannya -> semua posisi hilang tiap restart).
        data = {
            "token": pool,
            "state": machine.state.name,
            "enrichment": getattr(self, "_last_enrichment", {}).get(pool),
            "entries": machine._entries,
            "avg_entry": machine._avg_entry,
            "baseline_price": machine._baseline_price,
            "peak_price": machine._peak_price,
            "peak_ts": machine._peak_ts,
            "low_after_peak": machine._low_after_peak,
            "no_new_low_streak": machine._no_new_low_streak,
            "reclaim_level": machine._reclaim_level,
            "reclaim_streak": machine._reclaim_streak,
            "dead_bars": machine._dead_bars,
            "dist_bars": machine._dist_bars,
            "active_bars": machine._active_bars,
            "tp_tiers_used": sorted(machine._tp_tiers_used),
            "sl_triggered": machine._sl_triggered,
            "time_stop_triggered": machine._time_stop_triggered,
            "seeded": True,
            "ts": time.time(),
        }
        pos = self.executor.positions.get(pool)
        if pos is not None:
            data["position"] = {
                "cost_usd": pos.cost_usd,
                "units": pos.units,
                "avg_entry": pos.avg_entry,
                "entries": pos.entries,
            }
            data["capital"] = self.executor.capital
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    # ── telegram ──

    def _notify(self, msg: str):
        if self.telegram_token and self.telegram_chat:
            try:
                import urllib.request
                url = (f"https://api.telegram.org/bot{self.telegram_token}"
                       f"/sendMessage?chat_id={self.telegram_chat}"
                       f"&text={urllib.parse.quote(msg)}")
                urllib.request.urlopen(url, timeout=10)
            except Exception:
                pass
        else:
            print(f"  [ALERT] {msg}")

    # ── core loop ──

    def _journal(self, ts: float, token: str, kind: str, price: float,
                 usd: float, units: float, msg: str):
        with open(self.journal_csv, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow([f"{ts:.0f}", token, kind, f"{price:.8f}", f"{usd:.2f}",
                        f"{units:.6f}", msg])

    def _process_pool(self, pool: str) -> None:
        """Update + step satu pool. Return None. Skip kalau pool sudah terminal."""
        try:
            # Skip kalau sudah terminal (DEAD/EXITED/DISTRIBUTING) — tidak perlu
            # fetch snapshot lagi, state tidak akan berubah.
            machine = self.machines.get(pool)
            if machine is not None and machine.is_terminal:
                self.machines.pop(pool, None)
                return

            snaps = _fetch_ohlcv(self.cfg, pool)
            _sleep()
            snap_now = gecko_pool_snapshot(self.cfg, pool, network=self.cfg.network)
            _sleep()
            # ts=0 dari snapshot API (pemanggil mengisi) — isi time of fetch sekarang,
            # bukan nanti saat kwargs-if (kalau tidak ada kwargs, ts tetap 0 -> journal ts=0)
            if snap_now.ts == 0.0:
                snap_now = MarketSnapshot(
                    ts=time.time(),
                    price_usd=snap_now.price_usd,
                    volume_usd=snap_now.volume_usd,
                    liquidity_usd=snap_now.liquidity_usd,
                )

            machine = self.machines.get(pool)
            if machine is None:
                machine = PostPumpReclaimMachine(pool, self.cfg)
                self.machines[pool] = machine
                # Replay history SEKALI sebagai warm-up (bangun state machine
                # dari data historis). TIDAK apply ke executor & TIDAK journal —
                # ini backtest historis, bukan trade live.
                if not self._was_seeded(pool):
                    for s in snaps:
                        machine.step(s)
                    # Setelah warm-up: kalau state sudah terminal ATAU sudah
                    # ACTIVE (punya posisi dari history), JANGAN track live.
                    # Bot hanya buka posisi BARU yang terjadi setelah live mulai.
                    if machine.is_terminal or machine.state == MachineState.ACTIVE:
                        self.machines.pop(pool, None)
                        self._save_state(pool, machine)
                        return

            # step snapshot terkini + wallet/gmgn layer (HANYA bar baru, bukan replay)
            # OPTIMASI RATE LIMIT: wallet/gmgn hanya dipanggil saat machine sudah
            # dekat entry (PUMPED/RETRACING/ABSORBED/RECLAIMED). Pool yang masih
            # INIT/WATCHING tidak butuh data wallet — hemat ~80% panggilan API.
            kwargs = {}
            near_entry = machine.state in (
                MachineState.PUMPED, MachineState.RETRACING,
                MachineState.ABSORBED, MachineState.RECLAIMED,
            )
            # signal utk LADS (observasional)
            sm_buys = 0
            wl_matches = 0
            wl_consistent = 0
            if near_entry:
                wl = _wallet_data(self.cfg, pool)
                gm = _gmgn_data(self.cfg, pool)
                # GMGN enrichment (31/08): KARNE fields yang n/a — TIDAK masuk
                # MarketSnapshot (dataclass market-data); disimpan di variabel lokal
                # utk KARNE block + state. Bug 31/08: di-spread ke snapshot → TypeError.
                enrichment = None
                try:
                    tok_addr = gecko_pool_token_address(self.cfg, pool, network=self.cfg.network)
                    if tok_addr:
                        from trenches.gmgn_enrich import enrich_token, karne_fields
                        _sleep()
                        en = enrich_token(tok_addr, chain=("sol" if self.cfg.network == "solana" else self.cfg.network),
                                          with_holders=True)
                        if en:
                            enrichment = {"karne": karne_fields(en),
                                          "info": {k: en.get(k) for k in
                                                   ("holder_count", "lp_locked_ratio",
                                                    "dev_creator_status", "dev_launch_count",
                                                    "cto_flag", "top10_rate")}}
                except Exception:
                    enrichment = None
                if not hasattr(self, "_last_enrichment"):
                    self._last_enrichment = {}
                if enrichment:
                    self._last_enrichment[pool] = enrichment
                if wl:
                    kwargs.update(holders=wl.get("holders"),
                                  top10_concentration=wl.get("top10_concentration"))
                if gm:
                    kwargs["gmgn_security"] = gm
                # Smart money signal (observasional): apakah token ini baru
                # dibeli smart money? Tidak mengubah keputusan — hanya log utk
                # evaluasi apakah signal punya nilai prediktif.
                try:
                    tok = gecko_pool_token_address(self.cfg, pool, network=self.cfg.network)
                    _sleep()
                    if tok:
                        sm = _smartmoney_signal(self.cfg, tok, self._smartmoney_cache,
                                                self._smartmoney_ts)
                        if sm:
                            sm_buys = sm
                            print(f"  [SM] {pool[:10]} {sm}x smart-money buy")
                except Exception:
                    pass
                # Wallet verified cross-check (berbobot profil): apakah wallet
                # KONSISTEN/SELEKTIF dari watchlist verified hold token ini?
                try:
                    from tools.grand_crosscheck import (
                        load_wallets_with_weight, cross_check_token, cross_check_score)
                    wv = getattr(self, "_verified_wallets", None)
                    if wv is None:
                        wv = load_wallets_with_weight()
                        self._verified_wallets = wv
                    if wv:
                        tok2 = gecko_pool_token_address(self.cfg, pool, network=self.cfg.network)
                        _sleep()
                        if tok2:
                            matches = cross_check_token(self.cfg, tok2, wv)
                            sc = cross_check_score(matches)
                            if sc["n"] > 0:
                                wl_matches = sc["n"]
                                wl_consistent = sc["consistent"]
                                print(f"  [WALLET] {pool[:10]} {sc['n']} verified "
                                      f"(weighted={sc['weighted']}, consistent={sc['consistent']})")
                except Exception:
                    pass

            if kwargs:
                snap_now = MarketSnapshot(
                    ts=snap_now.ts or (snaps[-1].ts + 300 if snaps else time.time()),
                    price_usd=snap_now.price_usd,
                    volume_usd=snap_now.volume_usd,
                    liquidity_usd=snap_now.liquidity_usd,
                    **kwargs,
                )
            events = machine.step(snap_now)
            for ev in events:
                if ev.kind != EventKind.NOTE:
                    self.executor.apply(pool, ev)
                    if ev.kind == EventKind.BUY_TRANCHE:
                        pos_buy = self.executor.positions.get(pool)
                        usd_buy = pos_buy.entries[-1][2] if pos_buy and pos_buy.entries else 0.0
                        self._journal(ev.ts, pool, ev.kind.name, ev.price_usd,
                                      usd_buy, ev.close_frac, ev.msg)
                        units_buy = pos_buy.units if pos_buy else 0.0
                        self._notify(f"🟢 [TRENCHES-{self.cfg.network.upper()}] BUY {pool[:10]} "
                                     f"{ev.msg} | ${usd_buy:,.0f} ({ev.close_frac:.0%}) | "
                                     f"units {units_buy:,.2f} | cash sisa ${self.executor.capital:,.0f}")
                    elif ev.kind in (EventKind.SELL_TP, EventKind.SELL_SL,
                                     EventKind.SELL_TIME, EventKind.SELL_FULL):
                        self._journal(ev.ts, pool, ev.kind.name, ev.price_usd,
                                      self.executor.realized_pnl, ev.close_frac, ev.msg)
                        self._notify(f"🔴 [TRENCHES-{self.cfg.network.upper()}] {ev.kind.name} {pool[:10]} "
                                     f"{ev.msg} | realized PnL ${self.executor.realized_pnl:+,.2f} | "
                                     f"capital ${self.executor.capital:,.0f}")

            if machine.is_terminal:
                self._save_state(pool, machine)
                self.machines.pop(pool, None)
            else:
                self._save_state(pool, machine)

            # LADS score (observasional, konsep mage) — log absorpsi/re-accumulation
            if near_entry:
                try:
                    lads = _lads_score(machine, snap_now, sm_buys, wl_matches, wl_consistent)
                    if lads is not None:
                        print(f"  [LADS] {pool[:10]} {lads:.2f} "
                              f"(sm={sm_buys} wl={wl_matches} c={wl_consistent})")
                except Exception:
                    pass

            # KARNE (observasional, checklist rapor 0-12) — laporan terstruktur,
            # tidak mengubah keputusan. Data = yang sudah di-fetch utk layer lain.
            if near_entry:
                try:
                    from tools.karne import compute_karne, format_karne
                    prev_h = None
                    hist = getattr(machine, "_snapshots", [])[:-1]
                    for s in reversed(hist):
                        if getattr(s, "holders", None):
                            prev_h = s.holders
                            break
                    k = compute_karne(snap_now, gm, wl,
                                      holders_now=snap_now.holders,
                                      holders_prev=prev_h)
                    print(f"  {format_karne(pool, k)}")
                    if enrichment:
                        kf = enrichment.get("karne") or {}
                        info = enrichment.get("info") or {}
                        print(f"  [ENRICH] {pool[:10]} LP_locked={kf.get('lp_locked')} "
                              f"distribusi={kf.get('distribusi')} dev_bersih={kf.get('dev_bersih')} "
                              f"sosial={kf.get('sosial>1w')} | dev_status={info.get('dev_creator_status')} "
                              f"launches={info.get('dev_launch_count')} CTO={info.get('cto_flag')}")
                except Exception:
                    pass

        except RateLimitError:
            # 429: tandai pool utk retry prioritas cycle berikutnya + tempo
            # lambat sebentar (jangan buang — dulu pool ini menunggu 15 mnt).
            self._rate_limited.add(pool)
            time.sleep(5)
            print(f"  [429] {pool[:12]} — retry cycle berikutnya")
        except DataSourceError as e:
            self._rate_limited.discard(pool)
            print(f"  [skip] {pool[:12]} {str(e)[:60]}")

    def _cached_pools(self) -> list[str]:
        """Daftar pool yang punya cache CSV (eligible — sudah di-filter saat collect)."""
        if not self.pools_dir.exists():
            return []
        return [p.stem for p in sorted(self.pools_dir.glob("*.csv"))]

    def _prioritized_pools(self) -> list[str]:
        """Pilih pool utk cycle ini: near-entry WAJIB masuk, sisanya round-robin.

        Dulu: first-20 urut abjad -> 43/63 pool SOL tidak pernah di-step dan
        pool ABSORBED/RECLAIMED/RETRACING justru sering di luar cap (dibiarkan
        membusuk). Sekarang:
          1. Pool dengan state near-entry (PUMPED/RETRACING/ABSORBED/RECLAIMED/
             ACTIVE) selalu masuk daftar.
          2. Pool yang kena 429 cycle lalu dapat prioritas (retry cepat).
          3. Sisa kapasitas diisi pool WATCHING/INIT round-robin (rotasi adil,
             semua pool akhirnya kebagian).
        """
        all_pools = self._cached_pools()
        if len(all_pools) <= self.max_pools:
            return all_pools

        def state_of(pool: str) -> str:
            f = self.state_dir / f"{pool}.json"
            try:
                return json.loads(f.read_text(encoding="utf-8")).get("state", "")
            except Exception:
                return ""

        # Tiered polling (30/08): pool WATCHING lama (state file tak berubah >48h)
        # hanya diambil 1/4 dari kuota sisa — menghemat kuota Gecko tanpa
        # mengorbankan near-entry. Track via rr_cursor parity.
        def state_age_h(pool: str) -> float:
            f = self.state_dir / f"{pool}.json"
            try:
                return (time.time() - f.stat().st_mtime) / 3600
            except Exception:
                return 0.0

        near, retry, rest, slow = [], [], [], []
        for p in all_pools:
            st = state_of(p)
            if st in ("PUMPED", "RETRACING", "ABSORBED", "RECLAIMED", "ACTIVE"):
                near.append(p)
            elif p in self._rate_limited:
                retry.append(p)
            elif state_age_h(p) > 48:
                slow.append(p)
            else:
                rest.append(p)
        # round-robin: rotasi titik mulai tiap cycle supaya WATCHING lama kebagian
        start = self._rr_cursor % max(1, len(rest))
        self._rr_cursor += 1
        rest = rest[start:] + rest[:start]
        # slow hanya diizinkan mengisi 1/4 slot sisa
        slow_quota = max(1, (self.max_pools - len(near) - len(retry)) // 4) if slow else 0
        picked = near + retry + rest + slow[:slow_quota]
        return picked[: self.max_pools]

    def run_forever(self):
        print(f"Live Paper Runner — poll {self.interval_s}s | track {self.max_pools} pool")
        print(f"Capital: ${self.cfg.capital_usd:,.0f} | wallet={'ON' if os.environ.get('BIRDEYE_API_KEY') else 'OFF'} "
              f"| gmgn={'ON' if (os.environ.get('GMGN_API_KEY') or (Path.home() / '.config' / 'gmgn' / '.env').exists()) else 'OFF'}")
        print("Track pool = yang sudah di-collect (data/pools/*.csv). Collect baru via tools/collect.py.")
        print("Ctrl+C untuk stop.\n")
        while True:
            cycle_start = time.time()
            pool_ids = self._prioritized_pools()
            # Refresh smart money cache 1x per cycle (bukan per pool)
            _refresh_smartmoney(self)
            processed = 0
            # Stagger antar-jaringan: RH offset +20 menit supaya SOL & RH tidak
            # menabrak di window rate-limit yang sama (30s terbukti kurang —
            # 429 starvation 30/08 malam: processed 12→6→4 saat collector jalan).
            stagger = 1200.0 if self.cfg.network != "solana" else 0.0
            if stagger:
                time.sleep(stagger)
            for pool in pool_ids:
                self._process_pool(pool)
                if pool not in self._rate_limited:
                    processed += 1  # tidak kena 429 = benar-benar diproses
                time.sleep(2)
            eq = self._equity_live()
            print(f"[{time.strftime('%H:%M:%S')}] cycle done | processed={processed}/{len(pool_ids)} "
                  f"| pools={len(self.machines)} | rl={len(self._rate_limited)} "
                  f"| equity=${eq:,.2f} | pnl=${self.executor.realized_pnl:,.2f}")
            elapsed = time.time() - cycle_start
            if elapsed < self.interval_s:
                time.sleep(self.interval_s - elapsed)

    def _last_price(self) -> float:
        """Harga rata-rata posisi terbuka utk mark-to-market sederhana.

        Bukan total nilai — equity() butuh harga, lalu mengalikan units.
        """
        try:
            prices = []
            for pool in list(self.executor.positions.keys()):
                snap = gecko_pool_snapshot(self.cfg, pool, network=self.cfg.network)
                _sleep()
                if snap.price_usd > 0:
                    prices.append(snap.price_usd)
                else:
                    snaps = _fetch_ohlcv(self.cfg, pool)
                    if snaps:
                        prices.append(snaps[-1].price_usd)
            if prices:
                return sum(prices) / len(prices)
        except Exception:
            pass
        return 0.0

    def _equity_live(self) -> float:
        """Equity mark-to-market live: capital + Σ(units × harga live per posisi).

        Lebih akurat daripada equity(harga_rata2) — tiap posisi dinilai di
        harga pool-nya sendiri.
        """
        value = self.executor.capital
        for pool, pos in self.executor.positions.items():
            try:
                snap = gecko_pool_snapshot(self.cfg, pool, network=self.cfg.network)
                _sleep()
                px = snap.price_usd
                if px <= 0:
                    snaps = _fetch_ohlcv(self.cfg, pool)
                    px = snaps[-1].price_usd if snaps else pos.avg_entry
                value += pos.units * (px if px > 0 else pos.avg_entry)
            except Exception:
                value += pos.units * pos.avg_entry
        return value


def main() -> int:
    parser = argparse.ArgumentParser(description="Live paper trading (PAPER ONLY)")
    parser.add_argument("--network", default="solana", help="geckoterminal network id (solana/robinhood/base)")
    parser.add_argument("--interval", type=float, default=900.0, help="poll interval detik")
    parser.add_argument("--max-pools", type=int, default=20)
    parser.add_argument("--capital", type=float, default=1_000.0)
    # Load .env repo (token Telegram) — Task Scheduler tidak mewarisi env user session
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    load_dotenv(Path(__file__).resolve().parent.parent.parent /
                "eth-usdc-base-bot" / ".env")  # fallback ke repo utama
    tg_token = (os.environ.get("TG_TOKEN") or os.environ.get("TELEGRAM_BOT_TOKEN"))
    tg_chat = (os.environ.get("TG_CHAT") or os.environ.get("TELEGRAM_CHAT_ID"))
    parser.add_argument("--telegram-token", default=tg_token)
    parser.add_argument("--telegram-chat", default=tg_chat)
    args = parser.parse_args()

    # Tee stdout -> file log (Task Scheduler jalan tanpa console; tanpa ini
    # semua print [SM]/[WALLET]/[LADS]/[KARNE] hilang). Append + flush.
    log_path = Path("logs") / f"live_paper_{args.network}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_f = open(log_path, "a", encoding="utf-8", buffering=1)

    class _Tee:
        def write(self, s):
            sys.__stdout__.write(s)
            log_f.write(s)

        def flush(self):
            sys.__stdout__.flush()
            log_f.flush()

    sys.stdout = _Tee()
    sys.stderr = _Tee()  # traceback juga masuk log — dulu crash diam-diam
    print(f"===== live_paper start {time.strftime('%Y-%m-%d %H:%M:%S')} "
          f"network={args.network} -> {log_path.name} =====")

    cfg = TrenchesConfig.from_settings(capital_usd=args.capital, network=args.network)
    runner = LivePaperRunner(
        cfg, interval_s=args.interval, max_pools=args.max_pools,
        telegram_token=args.telegram_token, telegram_chat=args.telegram_chat,
    )
    runner.run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
