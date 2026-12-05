"""LP Yield runner — poll pool snapshot, update posisi, journal, kill criteria."""
from __future__ import annotations

import os
import time
from pathlib import Path

from .config import LPConfig
from .state import LPState, init_journal, journal, load_state, save_state
from . import math_tools as m


def fetch_pool_snapshot(cfg: LPConfig) -> dict | None:
    """Snapshot pool dari GeckoTerminal: {price_net_usd, volume_24h, liquidity_usd}."""
    from trenches.data import _http_json  # reuse (User-Agent diset)
    try:
        j = _http_json(
            f"{cfg.geckoterminal_base}/networks/{cfg.network}/pools/{cfg.pool_address}")
        a = j["data"]["attributes"]
        price = float(a.get("base_token_price_usd") or 0)
        vol24 = float((a.get("volume_usd") or {}).get("h24") or 0)
        liq = float(a.get("reserve_in_usd") or 0)
        if price <= 0:
            return None
        return {"ts": time.time(), "price_net_usd": price,
                "volume_24h": vol24, "liquidity_usd": liq}
    except Exception:
        # Fallback DexScreener (kuota terpisah) — tadi malam Gecko 429 → tick skip 6h.
        try:
            import urllib.request as _u
            import json as _json
            u = ("https://api.dexscreener.com/latest/dex/tokens/"
                 "0xca9c78dd337a67f6e0077f65f5e9218719d30edf")  # NET token address
            req = _u.Request(u, headers={"Accept": "application/json"})
            j2 = _json.loads(_u.urlopen(req, timeout=15).read())
            pairs = [x for x in (j2.get("pairs") or [])
                     if x.get("chainId") == cfg.network
                     and (x.get("pairAddress") or "").lower() == cfg.pool_address.lower()]
            if pairs:
                px2 = pairs[0]
                price = float(px2.get("priceUsd") or 0)
                liq = float((px2.get("liquidity") or {}).get("usd") or 0)
                vol = float((px2.get("volume") or {}).get("h24") or 0)
                if price > 0:
                    return {"ts": time.time(), "price_net_usd": price,
                            "volume_24h": vol, "liquidity_usd": liq}
        except Exception:
            pass
        return None


def tick(state: LPState, snap: dict, cfg: LPConfig) -> tuple[LPState, dict]:
    """Satu tick: update fee/IL, rebalance bila perlu, return (state, journal_row)."""
    price = snap["price_net_usd"]
    pos = state.position
    row = {"ts": snap["ts"], "pool_price": price}

    # --- guard anti double-tick: dua proses paralel (cron agent + .bat run_forever)
    # bisa load state yang sama dan saling menimpa (rebalance_count reset,
    # fee/IL dobel, tick duplikat di journal). Gate pakai last_tick_ts =
    # ts snapshot tick terakhir yang SELESAI diproses tersimpan di state.
    if pos.usdc_in > 0 and state.last_tick_ts > 0:
        gap = snap["ts"] - state.last_tick_ts
        if gap < cfg.interval_s * 0.5:
            row.update(kind="SKIP", position_value=m.position_value(
                pos.usdc_in, pos.entry_price_net_usd, price),
                capital=state.capital_usdc, fee_period=0.0, il_period=0.0,
                equity=state.capital_usdc + m.position_value(
                    pos.usdc_in, pos.entry_price_net_usd, price),
                hodl_equity=m.hodl_value(pos.usdc_in, pos.entry_price_net_usd, price),
                pnl_vs_hodl=0.0,
                msg=f"skip: tick valid terakhir {gap/60:.0f}m lalu (< {cfg.interval_s*0.5/3600:.0f}h) — indikasi proses paralel")
            return state, row

    # --- deposit pertama ---
    if pos.usdc_in <= 0:
        if state.capital_usdc < cfg.capital_usd:
            cfg = LPConfig.from_settings(**{**cfg.__dict__, "capital_usd": state.capital_usdc})
        pos.usdc_in = state.capital_usdc
        pos.entry_price_net_usd = price
        pos.last_rebalance_ts = snap["ts"]
        state.started_ts = state.started_ts or snap["ts"]
        state.capital_usdc = 0.0
        row.update(kind="DEPOSIT", position_value=pos.usdc_in, capital=0.0,
                   fee_period=0.0, il_period=0.0)
        row["msg"] = f"deposit ${pos.usdc_in:.0f} @ {price:.6f}"
        _finalize(state, row, price, pos, cfg)
        state.last_tick_ts = snap["ts"]
        return state, row

    # --- fee period (interval 6h) ---
    fee = m.fee_share(pos.usdc_in, snap.get("liquidity_usd", 0),
                      snap.get("volume_24h", 0), cfg.fee_tier,
                      cfg.fee_capture_rate, hours=cfg.interval_s / 3600.0)
    # K36 bid-bias: single-sided USDG range → fee beli lebih tebal saat dump
    if getattr(cfg, "bid_bias_mode", False) and price < pos.entry_price_net_usd:
        fee *= getattr(cfg, "bid_bias_fee_mult", 1.5)
    state.fee_accrued_usd += fee
    state.capital_usdc += fee  # fee masuk sebagai USD (auto-compound sederhana)

    # --- IL mark-to-market ---
    il_now = m.impermanent_loss(pos.usdc_in, pos.entry_price_net_usd, price)
    # K36 bid-bias: menanggung lebih banyak sisi token saat turun
    if getattr(cfg, "bid_bias_mode", False) and il_now < 0:
        il_now *= getattr(cfg, "bid_bias_il_mult", 1.25)
    il_period = il_now - state.il_accrued_usd
    state.il_accrued_usd = il_now

    # --- rebalance bila keluar range ---
    msg = ""
    if m.needs_rebalance(pos.entry_price_net_usd, price, cfg.rebalance_range_pct):
        cost = m.rebalance_cost(pos.usdc_in, cfg.rebalance_cost_pct)
        state.capital_usdc -= cost
        state.fee_accrued_usd -= cost
        pos.entry_price_net_usd = price
        pos.last_rebalance_ts = snap["ts"]
        state.rebalance_count += 1
        msg = f"rebalance #{state.rebalance_count} @ {price:.6f} (cost ${cost:.2f})"

    pos_val = m.position_value(pos.usdc_in, pos.entry_price_net_usd, price)
    hodl = m.hodl_value(pos.usdc_in, pos.entry_price_net_usd, price)
    equity = state.capital_usdc + pos_val
    pnl_vs_hodl = equity - hodl

    row.update(kind="TICK", position_value=pos_val, capital=state.capital_usdc,
               fee_period=fee, il_period=il_period, equity=equity,
               hodl_equity=hodl, pnl_vs_hodl=pnl_vs_hodl, msg=msg)
    _finalize(state, row, price, pos, cfg)
    state.last_tick_ts = snap["ts"]
    return state, row


def _finalize(state: LPState, row: dict, price: float,
              pos, cfg: LPConfig) -> None:
    pos_val = m.position_value(pos.usdc_in, pos.entry_price_net_usd, price) if pos.usdc_in > 0 else 0.0
    equity = state.capital_usdc + pos_val
    if equity > state.peak_equity_usd:
        state.peak_equity_usd = equity
    row.setdefault("position_value", pos_val)
    row.setdefault("equity", equity)
    row.setdefault("hodl_equity", row.get("hodl_equity", 0.0))
    row.setdefault("pnl_vs_hodl", row.get("equity", 0.0) - row.get("hodl_equity", 0.0))


def check_kill(state: LPState, cfg: LPConfig, equity_now: float) -> str | None:
    """Kill criteria: MDD > threshold ATAU (usia >= kill_days & PnL bersih < 0).

    Returns reason string kalau harus kill, None kalau lanjut."""
    if state.peak_equity_usd <= 0 or equity_now <= 0:
        return None
    # 1. max drawdown dari peak equity
    mdd_pct = (1 - equity_now / state.peak_equity_usd) * 100
    if mdd_pct > cfg.kill_max_drawdown_pct:
        return f"KILL: MDD {mdd_pct:.1f}% > {cfg.kill_max_drawdown_pct:.0f}% (equity ${equity_now:,.0f} vs peak ${state.peak_equity_usd:,.0f})"
    # 2. usia >= kill_days & PnL bersih (fee+IL) negatif
    if state.started_ts:
        age_days = (time.time() - state.started_ts) / 86400
        if age_days >= cfg.kill_days:
            pnl_net = state.fee_accrued_usd + state.il_accrued_usd
            if pnl_net < 0:
                return f"KILL: usia {age_days:.0f}h >= {cfg.kill_days}h & PnL bersih ${pnl_net:,.2f} < 0"
    return None




def _tg_send(text: str) -> None:
    """Kirim alert ke Telegram bot project (TELEGRAM_BOT_TOKEN/CHAT_ID dari .env)."""
    try:
        import urllib.request
        import urllib.parse
        env_path = Path(__file__).resolve().parent.parent.parent / ".env"
        token = os.environ.get("TELEGRAM_BOT_TOKEN")
        chat = os.environ.get("TELEGRAM_CHAT_ID")
        if (not token or not chat) and env_path.exists():
            for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("TELEGRAM_BOT_TOKEN="):
                    token = line.split("=", 1)[1].strip()
                elif line.startswith("TELEGRAM_CHAT_ID="):
                    chat = line.split("=", 1)[1].strip()
        if not token or not chat:
            return
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
        urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=10)
    except Exception:
        pass  # alert gagal tidak boleh matikan runner




def scan_competitor_pools(cfg: LPConfig, active_snap: dict) -> list[dict] | None:
    """Cari pool NET lain (dexscreener + K48b Krystal Cloud) dgn est fee share > pool aktif.

    Return list {pair, liq, vol24, fee_tier, est_share_usd_day, pool_address, ...}
    untuk pool yang unggul >25% dari pool aktif — info utk evaluasi + K35 migrate.
    K48b: kandidat di-enrich dgn fee24h REAL Krystal (bukan vol×tier), kandidat
    Krystal-only ikut ditambahkan, est_active juga dari Krystal bila tersedia
    (apples-to-apples). Fail-open: Krystal down → hasil dexscreener apa adanya.
    """
    import urllib.request, json as _json
    try:
        url = ("https://api.dexscreener.com/latest/dex/tokens/"
               "0xca9c78dd337a67f6e0077f65f5e9218719d30edf")  # NET token
        # K48b: UA WAJIB — tanpa UA dexscreener 403 (exception → None palsu
        # "0 kandidat"; Gecko tahan tanpa UA, dexscreener tidak)
        req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                   "User-Agent": "Mozilla/5.0"})
        j = _json.loads(urllib.request.urlopen(req, timeout=15).read())
        pairs = [p for p in (j.get("pairs") or [])
                 if p.get("chainId") == cfg.network and p.get("pairAddress") != cfg.pool_address]
        est_active = (active_snap["volume_24h"] * 0.015) * (cfg.capital_usd / max(1.0, active_snap["liquidity_usd"]))
        out = []
        for p in pairs:
            liq = float((p.get("liquidity") or {}).get("usd") or 0)
            vol = float((p.get("volume") or {}).get("h24") or 0)
            ft = float(p.get("feeTier") or 0) / 10000.0 if p.get("feeTier") else 0.009
            if liq <= 0 or vol <= 0:
                continue
            est = (vol * ft) * (cfg.capital_usd / liq)
            if est > est_active * 1.25 and liq > 50_000:  # threshold unggul 25% + liq min $50K
                out.append({"pair": f"{p.get('baseToken',{}).get('symbol')}/{p.get('quoteToken',{}).get('symbol')} {ft:.2%}",
                            "liq_usd": liq, "vol24_usd": vol,
                            "est_share_usd_day": round(est, 2),
                            "active_share_usd_day": round(est_active, 2),
                            "pool_address": (p.get("pairAddress") or "").lower(),
                            "fee_tier": ft})
        # ── K48b: enrich + kandidat Krystal-only (fee24h REAL, fail-open) ──
        try:
            from .krystal_api import fetch_pools, pool_metrics
            kpools = fetch_pools(chain_id=4663, limit=200, sort_by=1)
            if kpools:
                _net = "0xca9c78dd337a67f6e0077f65f5e9218719d30edf"
                by_addr = {}
                for kp in kpools:
                    toks = {((kp.get("token0") or {}).get("token") or {}).get("address", "").lower(),
                            ((kp.get("token1") or {}).get("token") or {}).get("address", "").lower()}
                    if _net in toks:
                        km = pool_metrics(kp)
                        by_addr[km["pool_address"]] = km
                # est_active dari Krystal bila pool aktif ter-cover (fee real, sumber sama)
                km_act = by_addr.get(cfg.pool_address.lower())
                if km_act and km_act["tvl_usd"] > 0 and km_act["fee24h"] > 0:
                    est_active = km_act["fee24h"] * (cfg.capital_usd / km_act["tvl_usd"])
                    for c in out:
                        c["active_share_usd_day"] = round(est_active, 2)
                # enrich kandidat dexscreener yang match
                for c in out:
                    km = by_addr.get(c.get("pool_address", ""))
                    if km and km["tvl_usd"] > 0 and km["fee24h"] > 0:
                        c["fee24h_real"] = km["fee24h"]
                        c["apr24h"] = km["apr24h"]
                        c["liq_usd"] = km["tvl_usd"]
                        c["fee_tier"] = km["fee_tier"]
                        c["est_share_usd_day"] = round(
                            km["fee24h"] * (cfg.capital_usd / km["tvl_usd"]), 2)
                # kandidat Krystal-only (tidak ada di dexscreener)
                seen = {c.get("pool_address") for c in out}
                for addr, km in by_addr.items():
                    if addr == cfg.pool_address.lower() or addr in seen:
                        continue
                    if km["tvl_usd"] <= 50_000 or km["fee24h"] <= 0:
                        continue
                    est = km["fee24h"] * (cfg.capital_usd / km["tvl_usd"])
                    if est > est_active * 1.25:
                        out.append({"pair": f"{km['pair']} {km['fee_tier']:.2%}",
                                    "liq_usd": km["tvl_usd"], "vol24_usd": km["vol24h"],
                                    "est_share_usd_day": round(est, 2),
                                    "active_share_usd_day": round(est_active, 2),
                                    "pool_address": addr, "fee_tier": km["fee_tier"],
                                    "fee24h_real": km["fee24h"], "apr24h": km["apr24h"],
                                    "src": "krystal"})
        except Exception:
            pass  # fail-open: hasil dexscreener tetap dipakai
        # K48b: re-filter pasca-enrichment — kandidat yang fee REAL-nya
        # ternyata TIDAK unggul (est krystal < threshold) dibuang supaya
        # tidak menyesatkan K35 (dexscreener vol×tier bisa overestimate).
        out = [c for c in out if c["est_share_usd_day"] > est_active * 1.25]
        out.sort(key=lambda x: -x["est_share_usd_day"])
        return out[:3]
    except Exception:
        return None


def _resolve_migrate_target(best: dict) -> tuple[str, float] | None:
    """K48b: (pool_address, fee_tier) pool pemenang.

    Kandidat K48b punya pool_address+fee_tier langsung (0 network call).
    Kandidat legacy (tanpa pool_address) → resolve via dexscreener ulang
    (match by liq — perilaku lama, dipertahankan).
    """
    if best.get("pool_address") and best.get("fee_tier"):
        return (best["pool_address"], float(best["fee_tier"]))
    import urllib.request, json as _json
    try:
        _j = _json.loads(urllib.request.urlopen(urllib.request.Request(
            "https://api.dexscreener.com/latest/dex/tokens/"
            "0xca9c78dd337a67f6e0077f65f5e9218719d30edf",
            headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"}),
            timeout=15).read())
        for _p in (_j.get("pairs") or []):
            _liq = float((_p.get("liquidity") or {}).get("usd") or 0)
            if _liq == best["liq_usd"] and _p.get("chainId") == "robinhood":
                _ft = float(_p.get("feeTier") or 0) / 10000.0 if _p.get("feeTier") else 0.009
                return (_p["pairAddress"], _ft)
    except Exception:
        return None
    return None


def _repo_root():
    return Path(__file__).resolve().parent.parent.parent


def run_forever(cfg: LPConfig | None = None) -> int:
    cfg = cfg or LPConfig()
    state = load_state()
    init_journal()
    print(f"LP Yield Bot — pool {cfg.pool_label} | capital ${cfg.capital_usd:,.0f} "
          f"| capture {cfg.fee_capture_rate:.0%} | rebalance ±{cfg.rebalance_range_pct:.0f}%")
    print("PAPER ONLY. Ctrl+C untuk stop.\n")
    while True:
        state = load_state()  # reload tiap iterasi: proses lain bisa update state
        snap = fetch_pool_snapshot(cfg)
        if snap is None:
            print(f"[{time.strftime('%H:%M:%S')}] fetch gagal (Gecko+DexScreener) — retry 5 menit")
            time.sleep(300)
            continue
        else:
            state, row = tick(state, snap, cfg)
            journal(row)
            print(f"[{time.strftime('%H:%M:%S')}] {row['kind']} | px={snap['price_net_usd']:.6f} "
                  f"| equity=${row.get('equity', 0):,.2f} "
                  f"| vsHODL=${row.get('pnl_vs_hodl', 0):+,.2f} "
                  f"| fee={row.get('fee_period', 0):+.2f} il={row.get('il_period', 0):+.2f} "
                  f"{('[' + row['msg'] + ']') if row.get('msg') else ''}")
            save_state(state)
            # Kill-switch (31/08 spec): MDD >20% ATAU (30d & PnL<0) -> stop & alert
            kill_reason = check_kill(state, cfg, row.get("equity", 0.0))
            if kill_reason:
                row = dict(row)
                row["kind"] = "KILL"
                row["msg"] = kill_reason
                journal(row)
                print(f"[{time.strftime('%H:%M:%S')}] STOP {kill_reason} (state disimpan)")
                _tg_send(f"[LP-YIELD] {kill_reason} - bot STOPPED (paper)")
                return 1
            # Competitor pool scan (31/08) + K35 auto-migrate (inspirasi Krystal):
            # pool kompetitor unggul >= 50% selama 3 scan berurutan → pindah posisi.
            comp = scan_competitor_pools(cfg, snap)
            if comp:
                print(f"  [POOL-SCAN] pool NET lain lebih menguntungkan:")
                for c in comp:
                    print(f"    {c['pair']} liq=${c['liq_usd']:,.0f} vol24=${c['vol24_usd']:,.0f} "
                          f"est share ${c['est_share_usd_day']}/hari (aktif: ${c['active_share_usd_day']}/hari)")
                # K35: streak tracking — unggul >=50% dgn liq >= \$100K (floor keamanan)
                best = comp[0]
                adv = (best["est_share_usd_day"] / max(1.0, best["active_share_usd_day"]) - 1) * 100
                if adv >= cfg.migrate_advantage_pct and best["liq_usd"] >= 100_000:
                    state.migrate_streak += 1
                    state.migrate_candidate = best["pair"]
                    if state.migrate_streak >= cfg.migrate_confirm_scans:
                        # K48b: resolusi target via _resolve_migrate_target
                        # (kandidat K48b: pool_address langsung, 0 network call;
                        #  legacy: dexscreener ulang match-by-liq)
                        try:
                            _win = _resolve_migrate_target(best)
                            if _win:
                                cost = abs(m.position_value(
                                    state.position.usdc_in,
                                    state.position.entry_price_net_usd,
                                    snap["price_net_usd"])) * cfg.migrate_cost_pct / 100.0
                                state.capital_usdc -= cost
                                cfg = cfg.from_settings(
                                    pool_address=_win[0],
                                    pool_label=best["pair"],
                                    fee_tier=_win[1])
                                state.position.entry_price_net_usd = snap["price_net_usd"]
                                state.position.last_rebalance_ts = snap["ts"]
                                state.migrate_streak = 0
                                state.migrate_candidate = ""
                                row = dict(row)
                                row["kind"] = "MIGRATE"
                                row["msg"] = (f"migrate pool → {best['pair']} "
                                              f"(unggul {adv:.0f}% x{cfg.migrate_confirm_scans} scan, "
                                              f"cost ${cost:.2f}) — K35")
                                journal(row)
                                _tg_send(f"[LP-YIELD] MIGRATE pool → {best['pair']} "
                                         f"(est +{adv:.0f}% fee share, cost ${cost:.2f})")
                                print(f"[{time.strftime('%H:%M:%S')}] {row['msg']}")
                        except Exception as _e:
                            print(f"  [K35] migrate gagal (fail-open): {str(_e)[:80]}")
                    else:
                        print(f"  [K35] streak {state.migrate_streak}/"
                              f"{cfg.migrate_confirm_scans} (adv {adv:.0f}%)")
                else:
                    state.migrate_streak = 0
                    state.migrate_candidate = ""
                row.setdefault("msg", "")
                row["msg"] = (row["msg"] + " " if row["msg"] else "") + "competitor pool unggul terdeteksi"
                journal(row)
                save_state(state)
            else:
                # tidak ada kompetitor unggul → reset streak
                if state.migrate_streak:
                    state.migrate_streak = 0
                    state.migrate_candidate = ""
                    save_state(state)
            # K36 copy-watch: token SM-discovery (src=smartmoney) dicatat sbg
            # kandidat copy-farm LP (observasi — belum auto-copy; butuh on-chain
            # position tracking whale, belum diimplement)
            try:
                import json as _json2
                _disc = _json2.loads((_repo_root() / "logs" / "regime_discovery.json")
                                     .read_text(encoding="utf-8"))
                _sm = [t for t, m in _disc.items() if m.get("src") == "smartmoney"]
                if _sm:
                    row2 = dict(row)
                    row2["kind"] = "COPY_WATCH"
                    row2["msg"] = (f"copy-farm kandidat (whale LP): {len(_sm)} token "
                                   f"SM-discovery aktif — observasi")
                    journal(row2)
            except Exception:
                pass
            # Telegram alert: kirim tiap tick, prefix per jenis event
            kind = row.get("kind", "TICK")
            emoji = "🔵" if kind == "DEPOSIT" else ("🔄" if kind == "REBALANCE" else ("🛑" if "KILL" in kind else "💵"))
            _tg_send(f"{emoji} [LP-YIELD] {kind} NET/USDG @ ${snap['price_net_usd']:,.2f} | "
                     f"equity ${row.get('equity', 0):,.2f} | vsHODL {row.get('pnl_vs_hodl', 0):+,.2f} | "
                     f"fee {row.get('fee_period', 0):+,.2f} il {row.get('il_period', 0):+,.2f}"
                     + (f" | {row['msg']}" if row.get("msg") else ""))
        hrs = cfg.interval_s / 3600
        print(f"[{time.strftime('%H:%M:%S')}] next tick in {hrs:.0f} jam")
        time.sleep(cfg.interval_s)
