# -*- coding: utf-8 -*-
"""K87 — Multi-Stage Climb Study (19/09).

Pertanyaan: bagaimana pola coin naik $1M→$10M→$100M secara konsisten?
Method:
  1. Sample: token dari journal + discovery (ARC/Robinhood) dgn jejak
     kenaikan (MFE > 100% ATAU mcap entry >= $1M).
  2. Backfill kline 4h (max ~540 bar = 90 hari) via gmgn_kline.
  3. Rekonstruksi mcap path per bar (mcap ≈ price × supply konstan →
     gunakan rasio price vs price_awal × mcap_awal).
  4. Deteksi stage crossings: $1M, $10M, $100M — catat durasi, max
     retrace per stage, volume expansion (avg vol stage-akhir vs awal).
  5. Klasifikasi: "consistent climber" (tiap stage retrace < 50% &
     high naik bertahap) vs "pump-dump" (single spike).
Output: data/k87_climb_study.csv + ringkasan konsol.
Paper-only, baca-saja data market (tidak ada eksekusi).
"""
from __future__ import annotations
import csv, json, os, sys, time
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from trenches.gmgn_kline import gmgn_kline  # noqa: E402

STAGES = [1e6, 10e6, 100e6]


def load_candidates():
    """Kumpulkan kandidat: (addr, symbol) dari journal + discovery."""
    cands = {}
    # journal: semua token dengan MFE>100% atau mcap>=1M
    jr = os.path.join(ROOT, "logs", "regime_journal.csv")
    if os.path.exists(jr):
        with open(jr, encoding="utf-8-sig", errors="ignore") as f:
            for r in csv.DictReader(f):
                sym = r.get("symbol") or ""
                tok = r.get("token") or ""
                try:
                    mfe = float(r.get("mfe_pct") or 0)
                except ValueError:
                    mfe = 0
                try:
                    mcap = float(r.get("mcap_usd") or 0)
                except ValueError:
                    mcap = 0
                if mfe > 100 or mcap >= 1e6:
                    cands[tok] = sym
    # discovery: semua token dgn symbol
    try:
        disc = json.load(open(os.path.join(ROOT, "logs", "regime_discovery.json"), encoding="utf-8"))
        for k, v in disc.items():
            if v.get("symbol") and k not in cands:
                cands[k] = v["symbol"]
    except Exception:
        pass
    return cands


def analyze_token(addr: str, symbol: str, out_rows: list, errs: list):
    """Fetch kline & deteksi stage crossings utk 1 token."""
    try:
        bars = gmgn_kline(addr, "robinhood", resolution="4h", max_candles=540)
    except Exception as e:
        errs.append(f"{symbol}: kline err {str(e)[:40]}")
        return
    if not bars or len(bars) < 20:
        errs.append(f"{symbol}: bar kurang ({len(bars) if bars else 0})")
        return
    # bar = [ts, open, high, low, close, volume]
    # mcap proxy: kita tidak tahu supply → pakai price path relatif.
    # Definisi stage pakai PRICE MULTIPLE dari close awal (10x, 100x)
    # karena mcap ∝ price (supply konstan dalam window kline).
    base_px = bars[0][4] or bars[0][1]
    if not base_px:
        return
    stage_targets = [10.0, 100.0]  # 10x, 100x dari base
    stage_state = {}  # stage_idx -> dict(cross_ts, peak_after, max_retrace, vol_start_avg, vol_end_avg)
    prev_high = base_px
    peak_since_cross = base_px
    vol_win = [b[5] for b in bars[:12]]  # 2 hari volume awal
    import statistics
    vol_start = statistics.mean(vol_win) if vol_win else 0
    for i, b in enumerate(bars):
        ts_, o, h, l, c, v = b
        px = c or h
        peak_since_cross = max(peak_since_cross, h or c)
        for si, target in enumerate(stage_targets):
            tgt_px = base_px * target
            if si not in stage_state and (h or c) >= tgt_px:
                stage_state[si] = {
                    "cross_ts": ts_, "cross_bar": i,
                    "peak_after": max(h or c, tgt_px),
                    "max_retrace": 0.0,
                }
            if si in stage_state and stage_state[si]["cross_bar"] <= i:
                st = stage_state[si]
                st["peak_after"] = max(st["peak_after"], h or c)
                # retrace dari peak (close-based):
                retrace = (st["peak_after"] - c) / st["peak_after"] * 100 if st["peak_after"] else 0
                st["max_retrace"] = max(st["max_retrace"], retrace)
                # volume avg 12 bar terakhir:
                if i >= 11:
                    st["vol_end_avg"] = statistics.mean([x[5] for x in bars[i-11:i+1]])
    # klasifikasi & output:
    n_stages = len(stage_state)
    consistent = all(stage_state[si]["max_retrace"] < 50 for si in stage_state)
    final_mult = (bars[-1][4] or bars[-1][1]) / base_px if base_px else 0
    max_mult = max((b[3] or b[4]) / base_px for b in bars if b[3] or b[4])
    for si in sorted(stage_state):
        st = stage_state[si]
        dur_h = None
        # durasi sampai peak-after: cari bar peak
        for b in bars[st["cross_bar"]:]:
            if (b[2] or b[4]) >= st["peak_after"]:
                dur_h = (b[0] - st["cross_ts"]) / 3600
                break
        out_rows.append({
            "symbol": symbol, "addr": addr, "stage": f"{int(stage_targets[si])}x",
            "cross_ts": st["cross_ts"], "dur_to_peak_h": round(dur_h or 0, 1),
            "peak_mult_from_base": round(st["peak_after"]/base_px, 1),
            "max_retrace_pct": round(st["max_retrace"], 1),
            "consistent": consistent,
        })
    out_rows.append({
        "symbol": symbol, "addr": addr, "stage": "FINAL",
        "cross_ts": bars[0][0], "dur_to_peak_h": round((bars[-1][0]-bars[0][0])/3600, 1),
        "peak_mult_from_base": round(max_mult, 1),
        "max_retrace_pct": "",
        "consistent": consistent,
    })


def main():
    out_csv = os.path.join(ROOT, "data", "k87_climb_study.csv")
    cands = load_candidates()
    print(f"[K87] kandidat: {len(cands)} token")
    out_rows, errs = [], []
    done = 0
    for addr, sym in cands.items():
        if len(addr) != 42:
            continue
        analyze_token(addr, sym, out_rows, errs)
        done += 1
        if done % 25 == 0:
            print(f"[K87] progress {done}/{len(cands)}")
        time.sleep(0.3)  # pacing GMGN
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["symbol", "addr", "stage", "cross_ts",
                                          "dur_to_peak_h", "peak_mult_from_base",
                                          "max_retrace_pct", "consistent"])
        w.writeheader()
        w.writerows(out_rows)
    # ringkasan:
    finals = [r for r in out_rows if r["stage"] == "FINAL"]
    climbers = [r for r in finals if r["peak_mult_from_base"] >= 10]
    consistent_climbers = [r for r in out_rows if r["stage"] != "FINAL" and r["consistent"]]
    print(f"\n[K87] SELESAI: {done} token dianalisis, {len(errs)} error")
    print(f"  token dgn stage 10x+  : {len([r for r in finals if r['peak_mult_from_base']>=10])}")
    print(f"  token dgn stage 100x+ : {len([r for r in finals if r['peak_mult_from_base']>=100])}")
    print(f"  consistent climbers (retrace<50%/stage): {len(set(r['addr'] for r in consistent_climbers))}")
    print(f"  output: {out_csv}")
    if errs[:5]:
        print("  contoh error:", errs[:5])


if __name__ == "__main__":
    main()
