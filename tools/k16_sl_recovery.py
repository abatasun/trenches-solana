# -*- coding: utf-8 -*-
"""K16 — SL RECOVERY-RATE STUDY (rebuild 2026-10-06).

Tujuan: token yang kena SL, PULIH atau TENGGELAM?
  PULIH     : live_px >  exit_price            (di atas level SL)
  TENGGELAM : live_px <  exit_price * 0.8      (-20% lebih dalam)
  NETRAL    : di antaranya

Sumber:
  - journal LIVE  : <ROOT>/logs/regime_journal.csv (SELL outcome<0)
  - map prefix    : <ROOT>/logs/regime_state/<FULL_TOKEN>.json (journal
                    menyimpan token terpotong 18 char)
  - harga live    : DexScreener (gate 429 + backoff, K93 lesson)

Output: APPEND ke <ROOT>/logs/k16_sl_recovery.jsonl
        (schema sama dgn file lama: {"ts":..., "sl_events":[...]})
        + ringkasan stdout: PULIH/TENGGELAM/NETRAL + recovery-rate.

Pakai: python tools/k16_sl_recovery.py [--days 7] [--limit 40] [--dry-run]
"""
from __future__ import annotations
import argparse, csv, json, os, sys, time, urllib.request, urllib.error, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from journal_sidecar import is_corrected, load_corrections       # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # D:/bots/trenches-playbook-bot
JOURNAL = os.path.join(ROOT, "logs", "regime_journal.csv")
STATE_DIR = os.path.join(ROOT, "logs", "regime_state")
OUT = os.path.join(ROOT, "logs", "k16_sl_recovery.jsonl")
UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}

def _get(url: str, tries: int = 3) -> dict | None:
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode("utf-8", "ignore"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 403):
                time.sleep(2.0 * (i + 1))       # 429 per-IP → backoff
                continue
            return None
        except Exception:
            time.sleep(1.0 * (i + 1))
    return None

def live_price(full_token: str, pool_hint: str | None = None) -> float | None:
    d = _get(f"https://api.dexscreener.com/latest/dex/tokens/{full_token}")
    pairs = (d or {}).get("pairs") or []
    if not pairs and pool_hint:
        d = _get(f"https://api.dexscreener.com/latest/dex/pairs/{pool_hint}")
        pairs = (d or {}).get("pairs") or []
    if not pairs:
        return None
    best = max(pairs, key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0))
    try:
        return float(best.get("priceUsd"))
    except (TypeError, ValueError):
        return None

def prefix_map() -> dict[str, str]:
    """prefix(18 char) -> alamat penuh, dari nama file state engine."""
    m = {}
    if os.path.isdir(STATE_DIR):
        for f in os.listdir(STATE_DIR):
            if f.endswith(".json"):
                full = f[:-5]
                for L in (16, 18):          # journal kadang simpan 16, kadang 18 char
                    m.setdefault(full[:L].lower(), full)
    return m

def sl_events(days: int, limit: int) -> list[dict]:
    """SELL dgn outcome<0 dalam N hari; entry = BUY terakhir sebelum SELL itu."""
    cutoff = time.time() - days * 86400
    rows = []
    with open(JOURNAL, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            try:
                ts = float(r.get("ts") or 0)
            except ValueError:
                continue
            if ts >= cutoff:
                rows.append(r)
    rows.sort(key=lambda r: float(r.get("ts") or 0))
    corr = load_corrections()
    last_buy: dict[str, dict] = {}
    out = []
    for r in rows:
        tok = (r.get("token") or "").strip()
        kind = (r.get("event_kind") or "").strip().upper()
        if kind == "BUY":
            last_buy[tok] = r
            continue
        if kind != "SELL":
            continue
        if is_corrected(corr, r.get("ts"), tok):         # artefak unit/px (sidecar) = bukan SL nyata
            continue
        try:
            outc = float(r.get("outcome_pct") or 0)
        except ValueError:
            continue
        if outc >= 0:
            continue
        try:
            exit_px = float(r.get("price") or 0)
        except ValueError:
            continue
        if exit_px <= 0:
            continue
        b = last_buy.get(tok) or {}
        out.append({
            "token16": tok, "symbol": (r.get("symbol") or "").strip(),
            "regime": (r.get("regime") or "").strip(),
            "ts": int(float(r.get("ts") or 0)), "exit_price": exit_px,
            "entry_price": (float(b["price"]) if b.get("price") else None),
            "outcome": round(outc, 2), "age_days": round((time.time() - float(r["ts"])) / 86400, 1),
        })
    out.sort(key=lambda e: -e["ts"])
    return out[:limit]

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    pm = prefix_map()
    evs = sl_events(a.days, a.limit)
    print(f"journal={JOURNAL}\nSL events {a.days}h terakhir: {len(evs)} | prefix map: {len(pm)} token")
    events, n_pulih = [], 0
    for e in evs:
        full = pm.get(e["token16"].lower())
        px = live_price(full) if full else None
        if px:
            vs = (px - e["exit_price"]) / e["exit_price"] * 100
            status = "PULIH" if px > e["exit_price"] else ("TENGGELAM" if px < e["exit_price"] * 0.8 else "NETRAL")
        else:
            vs, status = None, "NO_PRICE"
        if status == "PULIH":
            n_pulih += 1
        e.update({"live_px": px, "status": status, "vs_exit_pct": (round(vs, 1) if vs is not None else None),
                  "full_token": full})
        events.append(e)
        print(f"  {e['symbol']:10} {e['regime']:12} {e['outcome']:>7.1f}%  exit ${e['exit_price']:.8g} "
              f"live {'$%.8g' % px if px else '-':>14}  {status:8} vs_exit "
              f"{'%+.1f%%' % vs if vs is not None else '-'}")
        time.sleep(0.25)   # gate DexScreener

    ok = [e for e in events if e["status"] in ("PULIH", "TENGGELAM", "NETRAL")]
    rate = (n_pulih / len(ok) * 100) if ok else 0.0
    print(f"\nHASIL: PULIH {n_pulih} | TENGGELAM {sum(1 for e in ok if e['status']=='TENGGELAM')} | "
          f"NETRAL {sum(1 for e in ok if e['status']=='NETRAL')} | NO_PRICE {len(events)-len(ok)}")
    print(f"RECOVERY RATE: {rate:.1f}%  (baseline 02/09 = 75%)")
    if a.dry_run:
        print("[dry-run] tidak menulis apa pun.")
        return 0
    rec = {"ts": time.time(), "days": a.days, "n_events": len(events),
           "n_pulih": n_pulih, "recovery_rate": round(rate, 1), "sl_events": events}
    with open(OUT, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"[OK] snapshot di-append ke {OUT}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
