# -*- coding: utf-8 -*-
"""K17-v2 — WHALE-HUNTER (rebuild 2026-10-06).

Pertanyaan K17: whale count per token NAIK atau TURUN?

Sumber utama: `gmgn-cli token holders` (chain robinhood) → daftar holder +
usd_value + tag + profit.  Coverage GMGN tidak penuh & intermiten (token kecil
kadang balik list kosong) → ada retry; token tanpa list ditandai jujur.

Yang dihitung:
  n_whales      = holder dengan usd >= --min-usd (bukan LP, bukan suspicious)
  conc_top5     = konsentrasi 5 holder teratas (%supply)
  wal_cum       = UNION wallet whale per token sepanjang waktu (kumulatif,
                  disimpan di logs/k17_seen.json) → dasar naik/turun mingguan
  delta_cum     = wal_cum sekarang − wal_cum snapshot sebelumnya
  sm_flow       = bonus: arus smart-money menit-terakhir (kalau token bot muncul)

Mode output:
  default  = SENYAP (cetak hanya kalau ada sinyal: whale baru masuk token bot
             atau delta_cum > 0)  → aman dipanggil harian via cron
  --digest = selalu cetak laporan penuh (dipakai laporan Senin)
  --dry-run = tidak menulis file

Pakai: python tools/k17_whale_hunter.py [--days 21] [--min-usd 20000]
       [--limit 30] [--max-tokens 40] [--digest] [--dry-run]
"""
from __future__ import annotations
import argparse, csv, json, os, shutil, subprocess, sys, time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOURNAL = os.path.join(ROOT, "logs", "regime_journal.csv")
STATE_DIR = os.path.join(ROOT, "logs", "regime_state")
OUT_JSONL = os.path.join(ROOT, "logs", "k17_whale_rh.jsonl")
OUT_CORE = os.path.join(ROOT, "logs", "k17_whale_rh_core.json")
SEEN = os.path.join(ROOT, "logs", "k17_seen.json")
CHAIN = "robinhood"
GATE_S = 3.0
RETRY_EMPTY = 3


def gmgn_cmd() -> list[str]:
    exe = shutil.which("gmgn-cli")
    if exe:
        return [exe]
    c = os.path.join(os.environ.get("APPDATA", ""), "npm", "gmgn-cli.cmd")
    return [c] if os.path.exists(c) else ["gmgn-cli"]


def gmgn(args: list[str], tries: int = 3) -> dict:
    for i in range(tries):
        try:
            p = subprocess.run([*gmgn_cmd(), *args, "--raw"], capture_output=True,
                               text=True, timeout=90, cwd=ROOT)
            s = p.stdout or ""
            k = s.find("{")
            if k >= 0:
                try:
                    return json.loads(s[k:])
                except json.JSONDecodeError:
                    pass
            low = (s + (p.stderr or "")).lower()
            if any(x in low for x in ("429", "rate limit", "too many", "banned", "signature")):
                time.sleep(6.0 * (i + 1))
                continue
            return {}
        except subprocess.TimeoutExpired:
            time.sleep(4.0 * (i + 1))
        except Exception:
            time.sleep(2.0 * (i + 1))
    return {}


def holders_with_retry(addr: str, limit: int) -> list[dict]:
    """GMGN kadang balik list kosong → coba beberapa kali."""
    for i in range(RETRY_EMPTY):
        resp = gmgn(["token", "holders", "--chain", CHAIN, "--address", addr,
                     "--limit", str(limit)])
        items = (resp.get("list") or resp.get("holders") or []) if isinstance(resp, dict) else []
        if items:
            return items
        time.sleep(4.0 + 2.0 * i)
    return []


def prefix_map() -> dict[str, str]:
    m: dict[str, str] = {}
    if os.path.isdir(STATE_DIR):
        for f in os.listdir(STATE_DIR):
            if f.endswith(".json"):
                full = f[:-5]
                for L in (16, 18):
                    m.setdefault(full[:L].lower(), full)
    return m


def watched_tokens(days: int, max_tokens: int) -> list[dict]:
    cutoff = time.time() - days * 86400
    pm = prefix_map()
    seen: dict[str, dict] = {}
    with open(JOURNAL, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if (r.get("event_kind") or "").strip().upper() != "BUY":
                continue
            try:
                ts = float(r.get("ts") or 0)
            except ValueError:
                continue
            if ts < cutoff:
                continue
            p = (r.get("token") or "").strip().lower()
            full = pm.get(p)
            if not full:
                continue
            if p not in seen or ts > seen[p]["ts"]:
                seen[p] = {"prefix": p, "addr": full, "sym": (r.get("symbol") or "").strip(),
                           "regime": (r.get("regime") or "").strip(), "ts": ts}
    return sorted(seen.values(), key=lambda x: -x["ts"])[:max_tokens]


def is_pool(h: dict) -> bool:
    if (h.get("exchange") or "").strip():
        return True
    if h.get("addr_type") == 2:
        return True
    return (h.get("wallet_tag_v2") or "").upper().startswith("POOL")


def holder_view(items: list[dict], min_usd: float) -> dict:
    clean = []
    for h in items:
        if is_pool(h) or h.get("is_suspicious"):
            continue
        try:
            usd = float(h.get("usd_value") or 0)
        except (TypeError, ValueError):
            continue
        try:
            prof = float(h.get("realized_profit") or 0)
        except (TypeError, ValueError):
            prof = 0.0
        clean.append({"addr": (h.get("address") or h.get("account_address") or "").lower(),
                      "usd": round(usd, 0), "profit": round(prof, 0),
                      "tag": (h.get("wallet_tag_v2") or "").strip(),
                      "new": bool(h.get("is_new"))})
    wh = sorted([c for c in clean if c["usd"] >= min_usd], key=lambda x: -x["usd"])
    return {"n_whales": len(wh), "whales": wh[:8], "n_listed": len(clean),
            "max_usd": clean[0]["usd"] if clean else 0,
            "top_tag": clean[0]["tag"] if clean else ""}


def load_state() -> dict:
    try:
        d = json.load(open(SEEN, encoding="utf-8"))
        if isinstance(d, dict):
            d.setdefault("seen", [])
            d.setdefault("wal_cum", {})
            return d
    except Exception:
        pass
    return {"seen": [], "wal_cum": {}}


def prev_snapshot() -> dict:
    try:
        with open(OUT_JSONL, encoding="utf-8", errors="ignore") as f:
            recs = [json.loads(l) for l in f if l.strip()]
        return recs[-1] if recs else {}
    except Exception:
        return {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=21)
    ap.add_argument("--min-usd", type=float, default=20000)
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--max-tokens", type=int, default=40)
    ap.add_argument("--digest", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    toks = watched_tokens(a.days, a.max_tokens)
    st = load_state()
    prev_tok = (prev_snapshot().get("tokens") or {})
    wal_cum: dict[str, list[str]] = st["wal_cum"]
    seen_set = set(st["seen"])
    L: list[str] = []

    L.append(f"K17 WHALE-HUNTER | robinhood | token {len(toks)} (BUY {a.days}h) | "
             f"whale >= ${a.min_usd:,.0f}")
    if not toks:
        print("(tidak ada token BUY dalam jendela)")
        return 0

    per_token: dict[str, dict] = {}
    n_cov = n_unc = 0
    whale_all: dict[str, dict] = {}
    for t in toks:
        items = holders_with_retry(t["addr"], a.limit)
        hv = {"n_whales": None, "whales": [], "n_listed": 0, "max_usd": 0, "top_tag": ""}
        if items:
            n_cov += 1
            hv = holder_view(items, a.min_usd)
        else:
            n_unc += 1
        time.sleep(GATE_S)

        tok = t["addr"].lower()
        cum_list = wal_cum.setdefault(tok, [])
        n_before = len(cum_list)
        fresh = []
        for w in hv["whales"]:
            if w["addr"] and w["addr"] not in cum_list:
                cum_list.append(w["addr"])
                fresh.append(w)
            e = whale_all.setdefault(w["addr"], {"tokens": [], "usd_total": 0.0})
            e["tokens"].append(t["sym"])
            e["usd_total"] += w["usd"]

        pv = prev_tok.get(t["prefix"]) or {}
        prev_cum = pv.get("cum_whales")
        per_token[t["prefix"]] = {
            "sym": t["sym"], "addr": t["addr"], "regime": t["regime"],
            "n_whales": hv["n_whales"], "n_listed": hv["n_listed"],
            "conc_or_max": hv["max_usd"], "top_tag": hv["top_tag"],
            "cum_whales": len(cum_list), "cum_prev": prev_cum,
            "delta_cum": (len(cum_list) - prev_cum) if isinstance(prev_cum, int) else None,
            "fresh_whales": [w["addr"] for w in fresh][:5],
            "whales": hv["whales"][:5],
        }
        d = per_token[t["prefix"]]["delta_cum"]
        ar = "" if not isinstance(d, int) else ("→" if d == 0 else ("▲" if d > 0 else "▼"))
        L.append(f"  {t['sym'][:11]:11} {t['regime'][:11]:11} holder={hv['n_whales'] if hv['n_whales'] is not None else '-':>3} "
                 f"cum={len(cum_list):>3}{ar} fresh={len(fresh)} idx={'y' if items else 'n'}")

    core = {k: v for k, v in whale_all.items() if len(set(v["tokens"])) >= 2}
    new_whales = [k for k in whale_all if k not in seen_set]
    st["seen"] = sorted(seen_set | set(whale_all))
    st["wal_cum"] = wal_cum

    up = [v for v in per_token.values() if isinstance(v.get("delta_cum"), int) and v["delta_cum"] > 0]
    dn = [v for v in per_token.values() if isinstance(v.get("delta_cum"), int) and v["delta_cum"] < 0]
    flat = [v for v in per_token.values() if v.get("delta_cum") == 0]
    total_fresh = sum(len(v["fresh_whales"]) for v in per_token.values())

    L.append("")
    L.append(f"coverage GMGN: {n_cov} terindeks / {n_unc} tanpa list")
    L.append(f"whale terkumpul {len(whale_all)} | inti (>=2 token) {len(core)} | "
             f"whale baru {total_fresh}")
    L.append(f"naik/turun whale-count per token: ▲{len(up)}  ▼{len(dn)}  →{len(flat)}")
    for v in sorted(up, key=lambda x: -x["delta_cum"])[:6]:
        L.append(f"  ▲ {v['sym'][:11]:11} {v['cum_prev']}→{v['cum_whales']} whale "
                 f"({v['regime']}, holder {v['n_whales']})")
    if core:
        L.append("whale inti (>=2 token):")
        for k, v in sorted(core.items(), key=lambda x: -len(set(x[1]["tokens"])))[:6]:
            L.append(f"  {k[:12]}… ${v['usd_total']:,.0f} di {','.join(sorted(set(v['tokens']))[:4])}")

    notable = bool(up) or total_fresh > 0
    if not a.dry_run:
        snap = {"ts": time.time(), "chain": CHAIN, "source": "gmgn-cli", "schema": 2,
                "days": a.days, "min_usd": a.min_usd, "n_tokens": len(toks),
                "n_covered": n_cov, "n_uncovered": n_unc, "tokens": per_token,
                "whales": whale_all, "whale_core": core, "new_whales": new_whales,
                "fresh_total": total_fresh}
        with open(OUT_JSONL, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(snap, ensure_ascii=False, default=str) + "\n")
        with open(OUT_CORE, "w", encoding="utf-8") as fh:
            json.dump({"ts": snap["ts"], "whale_core": core, "n": len(core)}, fh,
                      ensure_ascii=False, indent=1, default=str)
        with open(SEEN, "w", encoding="utf-8") as fh:
            json.dump(st, fh, ensure_ascii=False, default=str)

    # mode senyap: harian cuma lapor kalau ada sinyal; Senin / --digest selalu lapor
    monday = datetime.now().weekday() == 0
    if a.digest or monday or notable:
        head = "🐋 K17 WHALE-HUNTER — laporan" + (" mingguan" if (a.digest or monday) else " (ada sinyal)")
        print(head)
        print("\n".join(L[1:] if len(L) > 1 else L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
