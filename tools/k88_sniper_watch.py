# -*- coding: utf-8 -*-
"""K88 — Real-time SL watch untuk INSIDER SNIPER (22/09, keputusan user).

Replikasi K85 untuk sniper: thread daemon tiap WATCH_INTERVAL_S cek harga
live open positions sniper; SL/trailing cross → potong & catat.
Sniper hanya 3-10 posisi → real-time penuh murah (3 fetch/cycle).

Mirror TIDAK termasuk (928 posisi = rate-limit hog + qty/cost tidak
lengkap di state) → K88-mirror = pasca-eval #2 dengan backfill data.

Usage: panggil start_k88_watch(state_path, journal_path, interval_s)
dari insider_sniper entrypoint (atau standalone thread).
Paper-only.
"""
from __future__ import annotations
import json, os, time, threading, urllib.request, ssl
from datetime import datetime, timezone

WATCH_INTERVAL_S = 180.0
SNIPER_SL_PCT = -35.0          # SL standar (sama dgn regime C/D)
SNIPER_TRAIL_PCT = 20.0        # trailing dari peak
_ctx = ssl.create_default_context()
_ctx.check_hostname = False
_ctx.verify_mode = ssl.CERT_NONE


def _fetch_price_dexscreener(addr: str):
    if not addr or len(addr) != 42:
        return None
    try:
        url = f"https://api.dexscreener.com/latest/dex/tokens/{addr}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        data = json.loads(urllib.request.urlopen(req, timeout=10, context=_ctx).read().decode("utf-8", "ignore"))
        best = None
        for pr in (data.get("pairs") or []):
            if pr.get("chainId") == "robinhood" and pr.get("priceUsd"):
                liq = (pr.get("liquidity") or {}).get("usd", 0)
                if best is None or liq > best[1]:
                    best = (float(pr["priceUsd"]), liq)
        return best[0] if best else None
    except Exception:
        return None


class K88Watch:
    def __init__(self, state_path: str, journal_path: str | None = None,
                 interval_s: float = WATCH_INTERVAL_S):
        self.state_path = state_path
        self.journal_path = journal_path
        self.interval = interval_s
        self.peak_track = {}  # token -> highest px seen
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def _load_state(self):
        with open(self.state_path, encoding="utf-8") as f:
            return json.load(f)

    def _save_state(self, st):
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(st, f, indent=1)

    def _journal(self, p, px, outcome, reason):
        """Tulis SELL ke sniper journal CSV (kalau ada)."""
        if not self.journal_path:
            return
        is_new = not os.path.exists(self.journal_path)
        with open(self.journal_path, "a", encoding="utf-8") as f:
            if is_new:
                f.write("ts,token,symbol,event_kind,price,qty,pnl_usd,outcome_pct,msg\n")
            ts_now = int(time.time() * 1000)
            f.write(f"{ts_now},{p.get('token','')},{p.get('symbol','')},SELL,"
                    f"{px:.8f},{p.get('qty',0):.2f},{p.get('pnl_usd',0):.2f},"
                    f"{outcome:.2f},{reason}\n")

    def check_once(self) -> list:
        """1 pass: cek semua open positions → potong yang cross SL/trail.
        Returns list of cut records."""
        st = self._load_state()
        pos = st.get("positions", {})
        if not pos:
            return []
        cuts = []
        for key, p in list(pos.items()):
            addr = p.get("token") or key
            sym = p.get("symbol", key[:10])
            entry = p.get("entry_price") or p.get("price")
            qty = p.get("qty", 0)
            live = _fetch_price_dexscreener(addr)
            if not live or not entry:
                continue
            # peak tracking (live):
            peak = max(self.peak_track.get(addr, entry), live)
            self.peak_track[addr] = peak
            outcome = (live / entry - 1) * 100 if entry else 0
            reason = None
            if outcome <= SNIPER_SL_PCT:
                reason = (f"K88 real-time SL: live {live:.6g} ≤ SL "
                          f"{SNIPER_SL_PCT}% (entry {entry:.6g})")
            elif live < peak * (1 - SNIPER_TRAIL_PCT / 100):
                reason = (f"K88 real-time trailing: {live:.6g} < peak "
                          f"{peak:.6g} -{SNIPER_TRAIL_PCT:.0f}%")
            if not reason:
                continue
            pnl = (live - entry) * qty
            p["exit_price"] = live
            p["exit_ts"] = int(time.time() * 1000)
            p["pnl_usd"] = round(pnl, 2)
            p["outcome_pct"] = round(outcome, 2)
            p["exit_reason"] = reason
            st.setdefault("closed_positions", []).append(p)
            del st["positions"][key]
            self._journal(p, live, outcome, reason)
            cuts.append({"symbol": sym, "exit_price": live, "pnl_usd": round(pnl, 2),
                         "outcome": round(outcome, 2), "reason": reason})
        if cuts:
            self._save_state(st)
        return cuts

    def loop(self):
        print(f"[K88] sniper real-time SL watch aktif (interval {self.interval:.0f}s)")
        while not self._stop.is_set():
            try:
                for c in self.check_once():
                    d = datetime.now(timezone.utc).strftime("%H:%M")
                    print(f"[{d}] 🔴 [K88] SELL {c['symbol']} @ {c['exit_price']:.6g} "
                          f"| PnL ${c['pnl_usd']:+,.2f} | {c['reason'][:60]}")
            except Exception as e:
                print(f"[{datetime.now(timezone.utc).strftime('%H:%M')}] [K88] err: {str(e)[:60]}")
            self._stop.wait(self.interval)


def start_k88_watch(state_path: str, journal_path: str | None = None,
                    interval_s: float = WATCH_INTERVAL_S) -> K88Watch:
    w = K88Watch(state_path, journal_path, interval_s)
    t = threading.Thread(target=w.loop, daemon=True)
    t.start()
    return w
