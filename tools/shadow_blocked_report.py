# -*- coding: utf-8 -*-
"""shadow_blocked_report.py — laporan outcome shadow gate-entry (blok), read-only.

Latar: shadow exit (TR8 dll) sudah punya tool vonis (shadow_exit_report.py) karena
tiap baris bayangan bisa di-join ke SELL nyata. Shadow GATE ENTRY (cdist/mkt/bvr)
baru mencatat kejadian blok — belum ada yang mengukur "apakah blok itu menguntungkan".
Tool ini menutup celah itu: join tiap baris blok ke kline 4h token (logs/regime_state)
dan hitung apa yang terjadi SETELAH blok bila entry diperbolehkan.

Sumber data (semua lokal, TANPA RPC/network):
  * logs/regime_shadow_cdist_blocked.jsonl  (K145) — px = harga saat blok, token16 = alamat penuh
  * logs/regime_shadow_mkt_blocked.jsonl    (K148) — entry_px, token16 TERPOTONG (prefix)
  * logs/regime_shadow_bvr_blocked.jsonl    (K144) — entry_px, token16 TERPOTONG (prefix)
  * logs/regime_state/<alamat>.json         — bars_4h [ts, o, h, l, c, vol] (window live engine)

Resolusi token:
  * 42 char  → alamat penuh, dipakai langsung.
  * < 42 char → prefix-match unik ke nama file regime_state + token unik di
    regime_journal.csv. Ambigu / tak ketemu → NO-DATA (jujur, tidak menebak).

Anti look-ahead:
  * Outcome horizon H = close bar 4h PERTAMA dengan bar_ts >= blok_ts + H.
    Bar ts-nya <= blok_ts tidak pernah dipakai; bar yang memuat blok_ts di
    dalam bar-nya juga tidak (close-nya belum final saat keputusan blok).

Vonis (per gate, per horizon):
  * outcome rata-rata < 0 → entry-yang-diblokir umumnya RUGI → gate BENAR (nyelametin $).
  * outcome rata-rata > 0 → entry-yang-diblokir umumnya PROFIT → gate SALAH (buang profit).
  * $ memakai lot hipotetis tetap (default $100/entry, dilabel eksplisit) — bukan
    P&L nyata, karena entry tidak pernah terjadi.
  * OOS split-waktu di tengah data: vonis sah bila tanda selisih konsisten TRAIN & OOS.

Caveat survivorship (dilaporkan eksplisit, pola _k114_counterfactual.py):
  hanya token yang MASIH terlacak (file state hidup + bar future) yang bisa diukur.
  Token yang mati/delisted → NO-DATA; arah bias dilaporkan, bukan disembunyikan.

Fail-open: file hilang/rusak/baris aneh ditelan dan dihitung sbg NO-DATA; tool tak
pernah raise kecuali --strict (untuk test). NOL efek ke keputusan trading.
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "logs"
STATE_DIR = LOGS / "regime_state"
JOURNAL = LOGS / "regime_journal.csv"

SOURCES = [
    ("cdist", LOGS / "regime_shadow_cdist_blocked.jsonl", "px"),
    ("mkt", LOGS / "regime_shadow_mkt_blocked.jsonl", "entry_px"),
    ("bvr", LOGS / "regime_shadow_bvr_blocked.jsonl", "entry_px"),
    # [K176 15/11] K175 shadow GMGN-blocked — counterfactual gate K84 (fields
    # security dibawa row: top10/bundler/rug_ratio/sell_tax/is_honeypot/wash).
    ("gmgn", LOGS / "regime_shadow_gmgn_blocked.jsonl", "entry_px"),
]

DEFAULT_HORIZONS_H = (24.0, 72.0)
DEFAULT_LOT_USD = 100.0

# --- BVR-STRATA (10/11): lapis buy/sell-dominated × vr-band, log-only NOL gate ---
# Snapshot bs_h1/vr K149 dibawa row blok BVR itu sendiri (fetch inline saat blok) ->
# join = key (token16, ts) persis, tanpa toleransi waktu.
BVR_DOM_SPLIT = 1.0     # bs_h1 > 1.0 = buy-dominated (tx buy > sell h1)
BVR_VR_SPLIT = 0.75     # band vr >= 0.75 = kandidat "mendekati lolos" (kasus longgar)


# ---------------------------------------------------------------- helpers
def _f(x):
    try:
        v = float(x)
        return v if v == v else None  # tolak NaN
    except Exception:
        return None


def read_jsonl(path: Path):
    """Baris JSON valid dari file; file hilang/rusak → [] (fail-open)."""
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def load_blocked_rows():
    """Gabung 3 sumber blok jadi baris seragam: (gate, ts, token16, symbol, entry_px)."""
    rows = []
    for gate, path, px_field in SOURCES:
        for r in read_jsonl(path):
            ts = _f(r.get("ts"))
            px = _f(r.get(px_field))
            if ts is None or px is None or px <= 0:
                continue
            rows.append({
                "gate": gate,
                "ts": ts,
                "token16": str(r.get("token16") or "").lower(),
                "symbol": str(r.get("symbol") or ""),
                "entry_px": px,
                "mcap_usd": _f(r.get("mcap_usd")),
                # [K158b 10/11] likuiditas saat blok (bila dicatat sumber) —
                # dipakai lapis LIQ>=FLOOR di report utk buang token zombie-
                # likuiditas yang membuat vonis "gate salah" palsu (kasus
                # 0x04d6aa liq $571 & 0xb6a906 liq ~$600 naik +81/+441%).
                "liq_usd": _f(r.get("liq_usd")),
                # BVR-STRATA (10/11): snapshot K149 dibawa row blok itu sendiri
                "bs_h1": _f(r.get("bs_h1")),
                "vr": _f(r.get("vr")),
                # [K176 15/11] fields security K175 (gmgn) — strata vonis threshold
                "top10": _f(r.get("top10")),
                "bundler": _f(r.get("bundler")),
                "rug_ratio": _f(r.get("rug_ratio")),
                "sell_tax": _f(r.get("sell_tax")),
                "wash_trading": r.get("wash_trading"),
                "regime": str(r.get("regime") or ""),
                "msg": str(r.get("msg") or "")[:160],
            })
    rows.sort(key=lambda x: x["ts"])
    return rows


def build_prefix_index():
    """prefix(14+ hex char) → set alamat penuh, dari nama file state + journal."""
    idx = defaultdict(set)
    for f in glob.glob(str(STATE_DIR / "*.json")):
        addr = os.path.basename(f)[:-5].lower()
        if addr.startswith("0x") and len(addr) == 42:
            idx[addr].add(addr)
    if JOURNAL.exists():
        try:
            with open(JOURNAL, encoding="utf-8", errors="replace") as fh:
                for row in csv.reader(fh):
                    if len(row) > 1:
                        tok = (row[1] or "").strip().lower()
                        if tok.startswith("0x") and len(tok) == 42:
                            idx[tok].add(tok)
        except Exception:
            pass
    # prefix → kandidat: kunci index yang diawali prefix
    keys = list(idx.keys())
    out = defaultdict(set)
    for k in keys:
        # setiap alamat penuh mendaftarkan dirinya; pemetaan prefix dilakukan saat lookup
        pass
    return keys


_ADDR_KEYS = None  # cache alamat penuh yang dikenal


def reset_resolve_cache():
    """Lupakan cache prefix (dipakai test & saat state file bertambah)."""
    global _ADDR_KEYS
    _ADDR_KEYS = None


def resolve_token(token16: str):
    """token16 → alamat penuh | None. Prefix-match WAJIB unik, else None."""
    global _ADDR_KEYS
    t = (token16 or "").strip().lower()
    if not t.startswith("0x"):
        return None
    if len(t) == 42:
        return t  # alamat penuh dipakai apa adanya (bar outcome ditangani load_bars)
    if len(t) < 10:
        return None  # terlalu pendek untuk unik → jangan menebak
    if _ADDR_KEYS is None:
        _ADDR_KEYS = build_prefix_index()
    hits = [a for a in _ADDR_KEYS if a.startswith(t)]
    return hits[0] if len(hits) == 1 else None


def load_bars(addr: str):
    """bars_4h token dari regime_state; [] bila tak ada."""
    if not addr:
        return []
    p = STATE_DIR / f"{addr}.json"
    if not p.exists():
        return []
    try:
        s = json.loads(p.read_text(encoding="utf-8"))
        bars = []
        for b in s.get("bars_4h") or []:
            try:
                bars.append((float(b[0]), float(b[4])))  # (bar_ts, close)
            except Exception:
                continue
        bars.sort(key=lambda x: x[0])
        return bars
    except Exception:
        return []


def px_sanity(row, bars, tol_pct=35.0):
    """K150 guard sisi baca: px blok harus masuk akal vs bar sekitar ts blok.

    Kasus FOBO: px tercatat 0.000417 (close bar basi 28/10, hasil warm-up replay)
    padahal harga sebenarnya 0.0025-0.0035 → outcome fiktif +688%. Baris dgn px
    menyimpang > tol_pct dari range bar [blok-1 bar, blok+1 bar] dianggap stale
    dan DITOLAK (di-laporkan sbg NO-DATA, bukan dibisukan).
    """
    px = _f(row.get("entry_px"))
    if not bars or not px or px <= 0:
        return True  # tak bisa dicek → biarkan lewat (outcome tetap None kalau tak ada bar)
    blk_ts = row["ts"]
    around = [c for ts, c in bars if blk_ts - 4.5 * 3600 <= ts <= blk_ts + 4.5 * 3600 and c > 0]
    if not around:
        return True  # tak ada bar pembanding → tak bisa divonis stale
    lo, hi = min(around) * (1 - tol_pct / 100), max(around) * (1 + tol_pct / 100)
    return lo <= px <= hi


def outcome_at(bars, entry_px: float, blk_ts: float, horizon_s: float):
    """Outcome % = close bar 4h PERTAMA dgn bar_ts >= blk_ts+horizon vs entry_px (anti look-ahead)."""
    return outcome_from_entry(bars, entry_px, blk_ts, horizon_s)


def outcome_from_entry(bars, entry_px: float, blk_ts: float, horizon_s: float):
    """Outcome % = (close bar pertama ts>=blk+H / entry_px - 1)*100. None bila tak ada bar."""
    if not bars or entry_px <= 0:
        return None
    target = blk_ts + horizon_s
    for ts, close in bars:
        if ts >= target and close > 0:
            return (close / entry_px - 1.0) * 100.0
    return None


# ---------------------------------------------------------------- agregasi
def agg_group(rows, bars_cache, horizon_s):
    """Agregasi satu grup baris utk satu horizon → dict ringkas + outcome per baris."""
    measured_rows = []
    nodata = 0
    stale = 0
    for r in rows:
        addr = bars_cache["addr"].get(id(r)) or resolve_token(r["token16"])
        bars_cache["addr"][id(r)] = addr
        bars = bars_cache.setdefault(addr, load_bars(addr)) if addr else []
        if not px_sanity(r, bars):
            stale += 1  # K150: px tidak masuk akal vs bar sekitar → jangan diukur
            continue
        o = outcome_from_entry(bars, r["entry_px"], r["ts"], horizon_s)
        if o is None:
            nodata += 1
        else:
            measured_rows.append({"addr": addr, "symbol": r["symbol"], "outcome": o,
                                  "mcap_usd": r.get("mcap_usd"),
                                  "liq_usd": r.get("liq_usd")})
    n = len(rows)
    outs = [x["outcome"] for x in measured_rows]
    return {
        "n": n,
        "measured": len(outs),
        "nodata": nodata,
        "stale": stale,
        "avg": statistics.fmean(outs) if outs else None,
        "med": statistics.median(outs) if outs else None,
        "pos": sum(1 for o in outs if o > 0),
        "neg": sum(1 for o in outs if o < 0),
        "rows": measured_rows,
    }


def verdict(a):
    if a["avg"] is None:
        return "NO-DATA"
    if a["avg"] < 0:
        return "GATE BENAR (entry-yang-diblok umumnya rugi)"
    if a["avg"] > 0:
        return "GATE SALAH (entry-yang-diblok sebenarnya profit)"
    return "NETRAL"


def token_level(outcomes):
    """Agregasi per token unik: (addr, symbol) → mean outcome.

    Mengatasi pseudoreplication (1 token kecatat berkali-kali krn dedupe per jam,
    semua baris memakai outcome bar yang sama) — 1 token = 1 suara.
    """
    by = defaultdict(list)
    for r in outcomes:
        by[r["addr"]].append(r)
    out = {}
    for addr, rs in by.items():
        vals = [x["outcome"] for x in rs]
        out[addr] = {
            "symbol": rs[0]["symbol"],
            "avg": statistics.fmean(vals),
            "n": len(vals),
            "mcap_max": max((x["mcap_usd"] for x in rs if x.get("mcap_usd") is not None), default=None),
        }
    return out


def fragility(tok_stats):
    """Tes rapuh: buang kontributor positif teratas → net berbalik negatif?"""
    vals = [v["avg"] for v in tok_stats.values()]
    if len(vals) < 3:
        return None
    net = sum(vals)
    top = max(vals)
    return net - top


def fmt_pct(x):
    return f"{x:+.1f}%" if x is not None else "—"


def bvr_strata_lines(g, bars_cache, hs, lot_usd):
    """BVR-STRATA (10/11): outcome per lapis buy/sell-dominated × vr-band, log-only.

    Strata dari snapshot K149 yang dibawa row blok itu sendiri (bs_h1/vr inline saat
    blok, join key (token16, ts) persis). Pertanyaan yang dijawab: apakah gate vr<1,0
    bisa dilonggarkan SELEKTIF — mis. hanya utk kandidat masih buy-dominated dgn vr
    mendekati 1,0 — tanpa membuka jendela buat kandidat yang sudah dijual habis?
    Vonis per strata pakai basis token-unik (anti pseudoreplication).
    NOL efek keputusan: blok ini hanya mencetak baris laporan.
    """
    lines = []
    strata = defaultdict(list)
    for r in g:
        bs, vr = r.get("bs_h1"), r.get("vr")
        if bs is None:
            continue  # tanpa snapshot K149 -> tak bisa dilapis
        dom = "BUY-dom" if bs > BVR_DOM_SPLIT else "SELL-dom"
        band = "vr>=0.75" if (vr is not None and vr >= BVR_VR_SPLIT) else "vr<0.75"
        strata[f"{dom}|{band}"].append(r)
    if not strata:
        return lines
    lines.append("        STRATA (bs_h1 × vr, log-only):")
    for key in sorted(strata):
        sub = strata[key]
        a = agg_group(sub, bars_cache, hs)
        if not a["measured"]:
            lines.append(f"          {key:20s} n={a['n']:3d} terukur 0 (NO-DATA {a['nodata']}, px-stale {a['stale']})")
            continue
        tlv = token_level(a["rows"])
        up = {k: v for k, v in tlv.items() if v["avg"] > 0}
        dn = {k: v for k, v in tlv.items() if v["avg"] <= 0}
        net = sum(v["avg"] for v in tlv.values())
        vonis = "melewatkan profit" if net > 0 else ("benar (blok memang rugi)" if net < 0 else "netral")
        lines.append(
            f"          {key:20s} n={a['n']:3d} terukur {a['measured']:3d} | avg {fmt_pct(a['avg'])} med {fmt_pct(a['med'])} "
            f"| token {len(tlv)} ({len(up)} naik/{len(dn)} turun) net {net:+.0f}pp → gate {vonis}"
        )
    return lines


def gmgn_strata_lines(g, bars_cache, hs):
    """GMGN-STRATA (K176, 15/11): vonis ambang gate K84 per alasan blok, log-only.

    Pertanyaan audit saran ChatGPT: apakah ambang K84 (top10>60%, bundler>30%,
    rug_ratio>0,3, sell_tax>10%, honeypot) terlalu longgar/ketat — dan bagaimana
    kandidat akan perform bila ambang digeser (mis. top10 25% ala ChatGPT)?
    Strata dari fields security yang dibawa row K175 itu sendiri (sec dari cache
    K84 saat blok). Basis token-unik (anti pseudoreplication), sama dgn BVR-STRATA.
    NOL efek keputusan: hanya mencetak baris laporan.
    """
    lines = []
    strata = defaultdict(list)
    for r in g:
        msg = (r.get("msg") or "").lower()
        reasons = []
        if "top10" in msg:
            reasons.append(f"top10>{(r.get('top10') or 0)*100:.0f}%")
        if "bundler" in msg:
            reasons.append("bundler")
        if "rug_ratio" in msg:
            reasons.append("rug_ratio")
        if "sell_tax" in msg:
            reasons.append("sell_tax")
        if "honeypot" in msg:
            reasons.append("honeypot")
        key = "+".join(reasons) if reasons else "sec-kosong/fail-open"
        strata[key].append(r)
    if not strata:
        return lines
    lines.append("        GMGN-STRATA (alasan blok K84, log-only):")
    for key in sorted(strata):
        sub = strata[key]
        a = agg_group(sub, bars_cache, hs)
        if not a["measured"]:
            lines.append(f"          {key:24s} n={a['n']:3d} terukur 0 (NO-DATA {a['nodata']}, px-stale {a['stale']})")
            continue
        tlv = token_level(a["rows"])
        up = {k: v for k, v in tlv.items() if v["avg"] > 0}
        dn = {k: v for k, v in tlv.items() if v["avg"] <= 0}
        net = sum(v["avg"] for v in tlv.values())
        vonis = "melewatkan profit" if net > 0 else ("benar (blok memang rugi)" if net < 0 else "netral")
        lines.append(
            f"          {key:24s} n={a['n']:3d} terukur {a['measured']:3d} | avg {fmt_pct(a['avg'])} med {fmt_pct(a['med'])} "
            f"| token {len(tlv)} ({len(up)} naik/{len(dn)} turun) net {net:+.0f}pp → blok {vonis}"
        )
    # --- lapis top10-band: distribusi nilai top10 utk uji ambang 25% vs 60% ---
    t10 = [(r.get("top10"), r) for r in g if r.get("top10") is not None]
    if t10:
        bands = {
            "top10 25-60% (zona saran ChatGPT)": [r for v, r in t10 if 0.25 <= v <= 0.60],
            "top10 >60% (ambang bot sekarang)": [r for v, r in t10 if v > 0.60],
            "top10 <25% (lolos kedua ambang)": [r for v, r in t10 if v < 0.25],
        }
        for bkey, sub in bands.items():
            if not sub:
                continue
            a = agg_group(sub, bars_cache, hs)
            if not a["measured"]:
                lines.append(f"          {bkey:36s} n={a['n']:3d} terukur 0")
                continue
            tlv = token_level(a["rows"])
            net = sum(v["avg"] for v in tlv.values())
            lines.append(
                f"          {bkey:36s} n={a['n']:3d} terukur {a['measured']:3d} | avg {fmt_pct(a['avg'])} "
                f"| token {len(tlv)} net {net:+.0f}pp"
            )
    return lines


def report(horizons_h=DEFAULT_HORIZONS_H, lot_usd=DEFAULT_LOT_USD, strict=False,
           min_liq=None) -> str:
    rows = load_blocked_rows()
    # [K177 15/11] filter likuiditas headline (CLI --min-liq, default ON 50k):
    # buang baris dgn liq_usd DI BAWAH floor ATAU tanpa snapshot liq sama sekali
    # — vonis headline bebas zombie-likuiditas (kasus 0xba1a2d: liq $0,47,
    # spike 90x fiktif yang membuat headline "GATE SALAH +8907%"). None = off
    # (tampilan mentah utk perbandingan). Baris terbuang selalu dilaporkan.
    dropped = 0
    if min_liq:
        kept = [r for r in rows if (r.get("liq_usd") or 0) >= min_liq]
        dropped = len(rows) - len(kept)
        rows = kept
    bars_cache = {"addr": {}}
    lines = ["=== SHADOW-BLOCKED REPORT (gate entry, read-only) ==="]
    if not rows:
        lines.append("tidak ada baris blok (setelah filter likuiditas) — kosong.")
        return "\n".join(lines)
    mid_ts = rows[len(rows) // 2 - 1]["ts"] if rows else 0.0
    _filt = (f" | filter liq>={min_liq/1000:.0f}k (dibuang {dropped} baris, "
             f"termasuk tanpa snapshot liq)" if min_liq else " | TANPA filter liq (mentah)")
    lines.append(f"baris blok: {len(rows)} (cdist/mkt/bvr/gmgn){_filt} | split-waktu tengah: "
                 f"{__import__('time').strftime('%d/%m %H:%M', __import__('time').localtime(mid_ts))}")
    lines.append(f"lot hipotetis ${lot_usd:.0f}/entry — BUKAN P&L nyata (entry tak pernah terjadi)")
    for h in horizons_h:
        hs = h * 3600.0
        lines.append(f"-- horizon T+{h:.0f} jam (close bar 4h pertama >= blok+{h:.0f}j) --")
        for gate in ("cdist", "mkt", "bvr", "gmgn"):
            g = [r for r in rows if r["gate"] == gate]
            if not g:
                continue
            a = agg_group(g, bars_cache, hs)
            tr = [r for r in g if r["ts"] < mid_ts]
            oo = [r for r in g if r["ts"] >= mid_ts]
            at = agg_group(tr, bars_cache, hs)
            ao = agg_group(oo, bars_cache, hs)
            save = -a["avg"] * lot_usd * a["measured"] / 100.0 if a["avg"] is not None else None
            lines.append(
                f"  {gate.upper():5s} n={a['n']:3d} | terukur {a['measured']:3d} "
                f"(NO-DATA {a['nodata']}, px-stale {a['stale']}) | "
                f"outcome avg {fmt_pct(a['avg'])} med {fmt_pct(a['med'])} | naik {a['pos']}/turun {a['neg']} | "
                f"${'' if save is None else ('+' if save >= 0 else '') + f'{save:,.0f}'} | {verdict(a)}"
            )
            lines.append(
                f"        TRAIN n={at['measured']} avg {fmt_pct(at['avg'])} | "
                f"OOS n={ao['measured']} avg {fmt_pct(ao['avg'])} "
                f"({'tanda konsisten' if (at['avg'] is not None and ao['avg'] is not None and (at['avg'] < 0) == (ao['avg'] < 0)) else '⚠️ tanda beda / sampel kurang'})"
            )
            # --- basis token unik (anti pseudoreplication) + tes rapuh ---
            if a["rows"]:
                ts = token_level(a["rows"])
                up = {k: v for k, v in ts.items() if v["avg"] > 0}
                dn = {k: v for k, v in ts.items() if v["avg"] <= 0}
                sum_up, sum_dn = sum(v["avg"] for v in up.values()), sum(v["avg"] for v in dn.values())
                net = sum_up + sum_dn
                ratio = f"{abs(sum_up / sum_dn):.1f}x" if sum_dn else "inf"
                top_sym, top_val = max(ts.items(), key=lambda kv: kv[1]["avg"])[1]["symbol"], \
                    max(v["avg"] for v in ts.values())
                top_share = f"{100 * top_val / sum_up:.0f}%" if sum_up > 0 else "?"
                frag = fragility(ts)
                frag_s = f"buang teratas → net {frag:+.0f}pp ({'⚠️ RAPUH: verdict berbalik' if (frag is not None and frag < 0 <= net) else 'robust'})" if frag is not None else "sampel <3 token"
                lines.append(
                    f"        TOKEN-UNIK {len(ts)} ({len(up)} naik {sum_up:+.0f}pp vs {len(dn)} turun {sum_dn:+.0f}pp) "
                    f"| net {net:+.0f}pp rasio {ratio} | teratas {top_sym} {top_val:+.0f}% = {top_share} dr positif | {frag_s}"
                )
            # --- [K158b 10/11] lapis LIQ>=FLOOR (anti zombie-likuiditas, log-only) ---
            # Vonis mentah bisa "GATE SALAH" hanya krn 1-2 token mikro-likuiditas
            # (liq <$10k) sky-rocket tak-realistis (slippage nyata >100% tak bisa
            # dieksekusi). Lapis ini mengukur ulang hanya baris liq_usd >= floor;
            # baris tanpa liq_usd tetap ikut vonis utama (bisa dibedakan).
            if a["rows"]:
                liq_floor = 50_000.0
                liq_rows = [x for x in a["rows"] if (x.get("liq_usd") or 0) >= liq_floor]
                if liq_rows and len(liq_rows) < len(a["rows"]):
                    aliq = {
                        "measured": len(liq_rows),
                        "avg": statistics.fmean(x["outcome"] for x in liq_rows),
                        "med": statistics.median(x["outcome"] for x in liq_rows),
                        "pos": sum(1 for x in liq_rows if x["outcome"] > 0),
                        "neg": sum(1 for x in liq_rows if x["outcome"] < 0),
                    }
                    tlv_l = token_level(liq_rows)
                    net_l = sum(v["avg"] for v in tlv_l.values())
                    lines.append(
                        f"        LIQ>={liq_floor/1000:.0f}k n={len(liq_rows)} "
                        f"(dibuang zombie: {len(a['rows'])-len(liq_rows)}) | avg {fmt_pct(aliq['avg'])} med {fmt_pct(aliq['med'])} "
                        f"| naik {aliq['pos']}/turun {aliq['neg']} | token {len(tlv_l)} net {net_l:+.0f}pp → "
                        f"{'BENAR (blok memang rugi)' if net_l < 0 else 'SALAH' if net_l > 0 else 'NETRAL'}"
                    )
            # --- BVR-STRATA (10/11): lapis buy/sell-dominated × vr-band (log-only) ---
            if gate == "bvr":
                lines.extend(bvr_strata_lines(g, bars_cache, hs, lot_usd))
            # --- [K176 15/11] GMGN-STRATA: vonis ambang K84 per alasan blok (log-only) ---
            if gate == "gmgn":
                lines.extend(gmgn_strata_lines(g, bars_cache, hs))
    lines.append("Caveat: hanya token masih terlacak yang terukur (survivorship); NO-DATA dilaporkan apa adanya.")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Outcome report shadow gate-entry (cdist/mkt/bvr/gmgn).")
    ap.add_argument("--horizons", default="24,72", help="horizon jam, koma (default 24,72)")
    ap.add_argument("--lot", type=float, default=DEFAULT_LOT_USD, help="lot hipotetis USD/entry (default 100)")
    ap.add_argument("--min-liq", type=float, default=50_000.0,
                    help="filter likuiditas headline USD (default 50000; 0 = mentah tanpa filter)")
    args = ap.parse_args(argv)
    try:
        hs = [float(x) for x in str(args.horizons).split(",") if x.strip()]
    except Exception:
        hs = list(DEFAULT_HORIZONS_H)
    # [K177] 0 = matikan filter (tampilan mentah); >0 = floor liq USD
    min_liq = float(args.min_liq) if args.min_liq and float(args.min_liq) > 0 else None
    print(report(horizons_h=hs, lot_usd=args.lot, min_liq=min_liq))
    return 0


if __name__ == "__main__":
    sys.exit(main())
