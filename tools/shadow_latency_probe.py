# -*- coding: utf-8 -*-
"""D1 — SHADOW LATENCY PROBE (read-only, OUT-OF-PROCESS).

Pertanyaan yang dijawab: berapa yang hilang karena exit stack HANYA dievaluasi
di on_bar() (bar 4 jam), bukan live?  Bot TIDAK disentuh sama sekali.

Cakupan: posisi LANE UTAMA (state.strategy_pos) + LANE SHADOW C (state.shadow_pos;
entry C yg ditahan).  Masing-masing dipasangkan dgn jurnalnya sendiri
(regime_journal.csv / regime_shadow_journal.csv).

Cara ukur (counterfactual, tanpa jaringan):
  1. tiap sweep baca logs/regime_state/*.json -> seluruh posisi terbuka
  2. harga LIVE diproksi dari doc.mcap_usd / entry_mcap (entry_mcap dari baris
     BUY jurnal yg px-nya cocok dgn pos.price); validasi-silang:
     bar_pct = (bar_c/entry_px-1)*100 harus dekat live_pct
  3. hitung apakah live-check akan menembak SEKARANG:
       would_cut   : live_pct <= -12%  & bars >= 2 & mfe < 10%
       would_sl    : live_pct <= (sl_px/entry_px-1)*100
       would_trail : live_pct <= peak_pct - trail_pct
  4. catat FIRST-BREACH (ts + pct) per token per kondisi
  5. saat posisi hilang dari state (= engine exit), pasangkan dgn baris SELL
     jurnal (lane sama) ber-ts >= sweep terakhir -> delta = fill_pct - breach_pct
     (pp yg hilang krn deteksi telat) + latency menit

Output: logs/shadow_latency_probe.jsonl (append) + logs/shadow_latency_state.json
Pakai : python tools/shadow_latency_probe.py --once [--quiet]
        python tools/shadow_latency_probe.py --loop --interval 300

READ-ONLY: tidak menulis state bot, tidak mengubah keputusan bot.
"""
from __future__ import annotations
import argparse, csv, json, os, re, sys, time, glob

ROOT = os.environ.get("REGIME_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_DIR = os.environ.get("SHADOW_STATE_DIR") or os.path.join(ROOT, "logs", "regime_state")
JOURNAL = os.environ.get("SHADOW_JOURNAL") or os.path.join(ROOT, "logs", "regime_journal.csv")
EXTRA_JOURNAL = os.environ.get("SHADOW_EXTRA_JOURNAL") or os.path.join(ROOT, "logs", "regime_shadow_journal.csv")
PROBE = os.environ.get("SHADOW_PROBE_PATH") or os.path.join(ROOT, "logs", "shadow_latency_probe.jsonl")
STATEF = os.environ.get("SHADOW_PROBE_STATE") or os.path.join(ROOT, "logs", "shadow_latency_state.json")

CUT_LABEL = float(os.environ.get("SHADOW_CUT_PCT", "-12.0"))
CUT_BARS = int(os.environ.get("SHADOW_CUT_BARS", "2"))
CUT_MFE = float(os.environ.get("SHADOW_CUT_MFE", "10.0"))
BUY_TOL = 1e-4
UNIT_BAND = 50.0    # sama dgn engine `_UNIT_BAND`: rasio exit/entry > 50× (atau < 1/50) = harga JUNK
LOCK = os.environ.get("SHADOW_PROBE_LOCK") or os.path.join(ROOT, "logs", "shadow_latency_probe.lock")
LOCK_STALE = int(os.environ.get("SHADOW_PROBE_LOCK_STALE", "900"))


def _load_json(path, default=None):
    """Baca JSON toleran-bahaya: rusak/terpotong -> simpan sbg .corrupt_* & pakai default.

    Kritis utk unattended: satu state rusak TIDAK boleh mematikan probe selamanya.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except Exception:
        try:
            os.replace(path, f"{path}.corrupt_{int(time.time())}")
        except OSError:
            pass
        return default


def _write_json(path, obj):
    """Tulis atomik (tmp + fsync + replace): pembaca tak pernah lihat JSON separuh."""
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


class _Lock:
    """Anti-tumpuk out-of-process. Dipakai sbg context manager -> True bila dapat lock.

    Lock basi (> LOCK_STALE detik, mis. proses dibunuh) diambil alih otomatis.
    """

    def __init__(self, path=None, stale=None):
        self.path = path or LOCK
        self.stale = LOCK_STALE if stale is None else stale
        self.fd = None

    def _acquire(self):
        self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(self.fd, str(os.getpid()).encode())

    def __enter__(self):
        try:
            self._acquire()
            return True
        except FileExistsError:
            try:
                age = time.time() - os.path.getmtime(self.path)
            except OSError:
                age = 0.0
            if age <= self.stale:
                return False
            try:
                os.replace(self.path, f"{self.path}.stale")
                self._acquire()
                return True
            except OSError:
                return False

    def __exit__(self, *exc):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
        try:
            os.remove(self.path)
        except OSError:
            pass
        return False


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _rows(path, want):
    try:
        with open(path, encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                if (r.get("event_kind") or "").upper().startswith(want):
                    yield r
    except FileNotFoundError:
        return


def load_buys():
    """token16 -> [(ts, price, mcap, lane), ...] dari baris BUY kedua jurnal."""
    m = {}
    for path, lane in ((JOURNAL, "main"), (EXTRA_JOURNAL, "shadow")):
        for r in _rows(path, "BUY"):
            ts, px = _f(r.get("ts")), _f(r.get("price"))
            mc = _f(r.get("mcap_usd"))
            if ts is None or px is None or not mc:
                continue
            m.setdefault((r.get("token") or "")[:16], []).append((ts, px, mc, lane))
    for v in m.values():
        v.sort(key=lambda x: x[0])
    return m


def match_entry(buys, tok16, entry_px, now, lane):
    """mcap entry: baris BUY terakhir <= now (lane sama diutamakan, px cocok)."""
    cand = [x for x in buys.get(tok16, []) if x[0] <= now + 1]
    if not cand:
        return None
    same = [x for x in cand if x[3] == lane] or cand
    if entry_px:
        exact = [x for x in same if abs(x[1] - entry_px) / entry_px < BUY_TOL]
        if exact:
            return exact[-1]
    return same[-1]


def read_open():
    out = {}
    for f in glob.glob(os.path.join(STATE_DIR, "*.json")):
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        tok16 = os.path.basename(f)[:16]
        for lane, field in (("main", "strategy_pos"), ("shadow", "shadow_pos")):
            sp = d.get(field)
            if not sp:
                continue
            out[tok16 + ("" if lane == "main" else "@sh")] = {
                "token16": tok16, "lane": lane, "sym": d.get("symbol"), "regime": d.get("strategy_regime"),
                "mcap_usd": _f(d.get("mcap_usd")), "liq_usd": _f(d.get("liquidity_usd")),
                "entry_px": _f(sp.get("price")), "tp_px": _f(sp.get("tp_px")), "sl_px": _f(sp.get("sl_px")),
                "trail_pct": _f(sp.get("trail_pct")), "trail_peak": _f(sp.get("trail_peak")),
                "bars": sp.get("bars"), "max_bars": sp.get("max_bars"), "mfe_pct": _f(sp.get("mfe_pct")),
                "mtime": os.path.getmtime(f), "bars_4h": d.get("bars_4h") or [],
            }
    return out


def snapshot(now=None, prev=None):
    now = now or time.time()
    opens = read_open()
    buys = load_buys()
    prev = prev if prev is not None else (_load_json(STATEF, {}) or {})
    fb = dict(prev.get("first_breach") or {})
    rows, open_state = [], {}

    for tok, p in sorted(opens.items()):
        e = p["entry_px"]
        if not e:
            continue
        b = match_entry(buys, p["token16"], e, now, p["lane"])
        entry_mcap = b[2] if b else None
        live_pct = ((p["mcap_usd"] / entry_mcap - 1) * 100) if (p["mcap_usd"] and entry_mcap) else None
        bars_c = p["bars_4h"]
        bar_c = None
        if bars_c:
            last = bars_c[-1]
            if isinstance(last, dict):
                bar_c = _f(last.get("c"))
            elif isinstance(last, (list, tuple)) and len(last) >= 5:
                bar_c = _f(last[4])          # format bot: [ts, o, h, l, c, vol]
        bar_pct = ((bar_c / e - 1) * 100) if (bar_c and e) else None
        peak_pct = ((p["trail_peak"] / e - 1) * 100) if (p["trail_peak"] and e) else None
        sl_pct = ((p["sl_px"] / e - 1) * 100) if (p["sl_px"] and e) else None
        trail_level = (peak_pct - p["trail_pct"] * 100) if (peak_pct is not None and p["trail_pct"] is not None) else None
        dev = abs(live_pct - bar_pct) if (live_pct is not None and bar_pct is not None) else None

        w_cut = (live_pct is not None and isinstance(p["bars"], int) and p["bars"] >= CUT_BARS
                 and (p["mfe_pct"] is None or p["mfe_pct"] < CUT_MFE) and live_pct <= CUT_LABEL)
        w_sl = (live_pct is not None and sl_pct is not None and live_pct <= sl_pct)
        w_tr = (live_pct is not None and trail_level is not None and live_pct <= trail_level)

        f = fb.setdefault(tok, {})
        for key, hit in (("cut", w_cut), ("sl", w_sl), ("trail", w_tr)):
            if hit and not f.get(key + "_ts"):
                f[key + "_ts"] = round(now, 2)
                f[key + "_pct"] = round(live_pct, 3)

        rows.append({
            "ts": round(now, 2), "event": "probe", "token16": p["token16"], "lane": p["lane"],
            "sym": p["sym"], "regime": p["regime"],
            "entry_px": e, "live_mcap": p["mcap_usd"], "entry_mcap": entry_mcap,
            "live_pct": None if live_pct is None else round(live_pct, 3),
            "bar_c": bar_c, "bar_pct": None if bar_pct is None else round(bar_pct, 3),
            "dev_pp": None if dev is None else round(dev, 2),
            "bars": p["bars"], "mfe_pct": p["mfe_pct"], "peak_pct": None if peak_pct is None else round(peak_pct, 2),
            "sl_pct": None if sl_pct is None else round(sl_pct, 2), "trail_level": None if trail_level is None else round(trail_level, 2),
            "would_cut": int(w_cut), "would_sl": int(w_sl), "would_trail": int(w_tr),
        })
        open_state[tok] = {"sym": p["sym"], "regime": p["regime"], "lane": p["lane"],
                           "entry_px": e, "bars": p["bars"]}

    # ---- posisi yg hilang (= engine sudah exit) -> pasangkan dgn fill jurnal (lane sama)
    sells = _load_sells()
    last_probe = prev.get("last_probe_ts") or prev.get("ts") or 0
    closes = []
    for tok, info in (prev.get("open") or {}).items():
        if tok in open_state:
            continue
        base = tok.split("@")[0]
        lane = info.get("lane") or "main"
        cand = [s for s in sells.get(base, []) if s["ts"] >= last_probe - 1 and s["lane"] == lane]
        if not cand:
            cand = [s for s in sells.get(base, []) if s["ts"] >= last_probe - 1]
        if not cand:
            continue
        s = cand[0]
        f = fb.get(tok) or {}
        # ---- GUARD UNIT (09/10): harga exit junk (mis. CREORA 0x016712 -> 0x00000386 = -99,98%)
        # tak boleh menodai delta pp. Latensi (waktu) tetap sah; delta harga DITEKAN.
        _e_px = info.get("entry_px")
        _ratio = (s["px"] / _e_px) if (s["px"] and _e_px) else None
        suspect = bool(_ratio is not None and (_ratio > UNIT_BAND or _ratio < 1.0 / UNIT_BAND))
        rec = {"ts": round(now, 2), "event": "close", "token16": base, "lane": lane,
               "sym": info.get("sym"), "regime": info.get("regime"), "exit_ts": s["ts"],
               "tag": s["tag"], "fill_pct": s["pct"], "usd": s["usd"], "exit_px": s["px"],
               "entry_px": _e_px, "ratio": None if _ratio is None else round(_ratio, 4),
               "suspect": int(suspect)}
        for key in ("cut", "sl", "trail"):
            bt, bp = f.get(key + "_ts"), f.get(key + "_pct")
            if bt:
                rec[key + "_breach_ts"] = bt
                rec[key + "_breach_pct"] = bp
                rec[key + "_latency_min"] = round((s["ts"] - bt) / 60.0, 1)
                if s["pct"] is not None and suspect:
                    rec[key + "_delta_suppressed"] = 1     # harga junk → jangan tulis delta
                elif s["pct"] is not None:
                    rec[key + "_delta_pp"] = round(s["pct"] - bp, 2)
        closes.append(rec)

    with open(PROBE, "a", encoding="utf-8") as fh:
        for r in rows + closes:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    # ---- prune first_breach: hapus yg sudah dipasangkan / basi (>30 hari) -> state tak tumbuh tanpa batas
    paired = {r["token16"] + ("" if (r.get("lane") or "main") == "main" else "@sh") for r in closes}
    for k in list(fb.keys()):
        if k in open_state:
            continue
        t0 = fb[k].get("cut_ts") or fb[k].get("sl_ts") or fb[k].get("trail_ts")
        if k in paired or (t0 and now - t0 > 30 * 86400):
            fb.pop(k, None)
    if len(fb) > 2000:
        for k, _ in sorted(fb.items(), key=lambda kv: kv[1].get("cut_ts") or kv[1].get("sl_ts") or 9e18)[:len(fb) - 2000]:
            fb.pop(k, None)

    _write_json(STATEF, {"ts": now, "last_probe_ts": now, "open": open_state, "first_breach": fb})
    return rows, closes, opens


def _load_sells():
    m = {}
    for path, lane in ((JOURNAL, "main"), (EXTRA_JOURNAL, "shadow")):
        for r in _rows(path, "SELL"):
            ts = _f(r.get("ts"))
            if ts is None:
                continue
            tag = re.sub(r"^\s*\[[^\]]*\]\s*", "", r.get("msg") or "").split("(")[0].strip()[:24]
            m.setdefault((r.get("token") or "")[:16], []).append(
                {"ts": ts, "pct": _f(r.get("outcome_pct")), "usd": _f(r.get("usd")),
                 "tag": tag, "px": _f(r.get("price")), "lane": lane})
    for v in m.values():
        v.sort(key=lambda x: x["ts"])
    return m


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--interval", type=int, default=300)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    if a.loop:
        while True:
            with _Lock() as got:
                if not got:
                    if not a.quiet:
                        print("[shadow-probe] skip: sweep lain masih jalan (lock)", flush=True)
                else:
                    try:
                        rows, closes, opens = snapshot()
                        if not a.quiet:
                            n_cut = sum(r["would_cut"] for r in rows)
                            print(f"[{time.strftime('%H:%M:%S')}] probe {len(rows)} pos · would_cut {n_cut} · close {len(closes)}", flush=True)
                    except Exception as exc:  # noqa: BLE001
                        print("[shadow-probe] error:", str(exc)[:120], flush=True)
            time.sleep(a.interval)
        return 0
    with _Lock() as got:
        if not got:
            print("[shadow-probe] skip: sweep lain masih jalan (lock) -> tidak append (anti-tumpuk)")
            return 0
        t0 = time.time()
        rows, closes, opens = snapshot()   # snapshot() sendiri yg append jsonl (baris 'open(PROBE, "a")')
        dur = time.time() - t0
    if not a.quiet:
        n_cut = sum(r["would_cut"] for r in rows); n_tr = sum(r["would_trail"] for r in rows)
        n_sh = sum(1 for r in rows if r.get("lane") == "shadow")
        n_sus = sum(r.get("suspect", 0) for r in closes)
        print(f"sweep {time.strftime('%Y-%m-%d %H:%M:%S')} ({dur:.2f}s): {len(rows)} posisi terbuka "
              f"(main {len(rows)-n_sh} / shadow {n_sh}) · would_cut={n_cut} · would_trail={n_tr} "
              f"· close_terdeteksi={len(closes)} (suspect/junk={n_sus})")
        print(f"append → {PROBE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
