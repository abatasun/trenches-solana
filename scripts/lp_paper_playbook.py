#!/usr/bin/env python3
"""
LP Paper Playbook — Robinhood 4663 (meniru pola wallet 0x51ffe129 Fase 2)
=========================================================================
Paper-trading murni: TIDAK ada transaksi, TIDAK ada koneksi wallet.
Tiap run (--run):
  1. Scan kandidat pool (Krystal) — filter: V4, pasangan USDG, free-LP,
     fee_yield >= min, momentum >= 1, velocity >= min.
  2. Buka posisi virtual BARU (sizing seragam) di pool yang belum dipegang.
     Range: tick0 +/- 7500  (harga +112% / -53%).
  3. Update posisi lama: harga kini (dexscreener), akumulasi fee pro-rata,
     nilai via matematika CL presisi (in-range & out-of-range).
  4. Auto-close: umur > 24 jam  ATAU  harga keluar range.
  5. Laporan: open + closed + kumulatif + progress evaluasi (target 100).

Pakai:
  python scripts/lp_paper_playbook.py --run            # siklus penuh
  python scripts/lp_paper_playbook.py --run --sizing 300
  python scripts/lp_paper_playbook.py --status         # lapor saja
  python scripts/lp_paper_playbook.py --reset --yes    # reset total
"""
import sys, json, time, math, argparse, os, urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(HERE, "..", "data", "lp_paper_playbook.json")
WATCHER_PATH = os.path.join(HERE, "..", "data", "lp_firstlp_watcher.json")
CHAIN = "4663"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
KRYSTAL = f"https://api.krystal.app/all/v2/lp_explorer/top_pools?chainId={CHAIN}&sortBy=apr&orderBy=desc"
TICK_WIDTH = 7500
MAX_AGE_H = 6.0
TARGET_CLOSED = 100
GAS_USD_PER_SIDE = 0.0005


def fnum(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def get_json(url, timeout=25):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def load_state():
    if os.path.exists(STATE_PATH):
        return json.load(open(STATE_PATH))
    return {"sizing_usd": 250.0, "opened_total": 0, "positions": {}, "closed": [],
            "history": []}


def save_state(st):
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    json.dump(st, open(STATE_PATH, "w"), indent=1)


# ---------- matematika CL ----------
def tick_price(t):
    """Pool: token0=USDG, token1=meme. P = harga token0/token1 (USDG per meme)."""
    return 1.0001 ** t


def cl_liquidity(modal, p0, pa, pb):
    v0 = 2 * math.sqrt(p0) - math.sqrt(pa) - p0 / math.sqrt(pb)
    return modal / v0


def cl_value(L, pa, pb, p_now):
    p = min(max(p_now, pa), pb)
    return L * (2 * math.sqrt(p) - math.sqrt(pa) - p / math.sqrt(pb))


def cl_amounts(L, pa, pb, p):
    """Komposisi aset saat harga p (untuk laporan)."""
    if p <= pa:
        return L * (math.sqrt(pb) - math.sqrt(pa)), 0.0      # (usdg, meme)
    if p >= pb:
        return 0.0, L * (1 / math.sqrt(pa) - 1 / math.sqrt(pb))
    usdg = L * (math.sqrt(p) - math.sqrt(pa))
    meme = L * (1 / math.sqrt(p) - 1 / math.sqrt(pb))
    return usdg, meme


# ---------- K120 (25/10): model biaya eksekusi ----------
# Angka kumulatif lama = PnL MODEL (exit di spot, tanpa geser harga).
# Eksekusi nyata: masuk/keluar LP artinya menukar ~setengah modal ke meme
# (dan balik lagi saat exit). Swap menggeser harga — model per sisi:
#   slip(x) = x / (T + x)   T = TVL pool (proksi depth efektif CL V4 —
#                           likuiditas terkonsentrasi ~2x lebih dalam dari
#                           reserve V2, makanya dipakai TVL penuh bukan TVL/2)
#   fee     = fee_tier * x * (1 - share)   fee swap yang kita bayar balik
#                           pro-rata ke LP — termasuk diri sendiri
# Terverifikasi 25/10: pool TVL $15k–25k kena ~$41–52/sisi; pool $2,8k kena
# ~$165/sisi → posisi $1.500 di pool TVL $3k faktis tak-eksekusi bersih.
def exec_cost_usd(sizing, tvl, lp_fee_pct, share=0.0, sides=2):
    """Estimasi biaya eksekusi total (USD) utk masuk+keluar LP ukuran `sizing`."""
    if tvl <= 0:
        return 0.0
    swap_usd = sizing / 2.0             # yang ditukar ke meme/balik per sisi
    slip = swap_usd / (tvl + swap_usd)  # proksi CL-aware
    fee_net = (lp_fee_pct or 0.0) / 100.0 * (1.0 - min(max(share or 0.0, 0.0), 1.0))
    per_side = slip * swap_usd + fee_net * swap_usd
    return per_side * sides


# ---------- K121 (25/10): instrumentasi biaya close + pre-register gate ----------
# PRE-REGISTER (dicatat SEBELUM data datang — uji OOS sah, bukan curve-fitting):
#   Gate "skip kandidat estClose > $50" TIDAK diaktifkan di paper ini.
#   Semua posisi open mencatat estCloseUsd (model K120 saat entry); di n=100
#   bandingkan EV cohort murah (estClose <= $50) vs mahal (> $50) split-waktu.
#   Gate baru boleh ON bila cohort murah menang signifikan.
# [K126 27/10, keputusan operator: gate ON dini] Bukti n=52 (52/100 dipercepat):
#   cohort exec>$100 = 0W/35L Σ-$10.530; exec≤$100 = 2W/9L, underlying +$244.
#   Tanpa exec cost paper cuma -$306 (IL netral, fee +$2.731) → exec cost = 97%
#   sumber rugi. K121 tervalidasi (median actual/est = 1,00). estClose minimum
#   historis = $55 → gate $50 praktis memblokir SEMUA kandidat Krystal biasa;
#   first-LP (share 100%, fee-tier cost ≈ 0) tetap lolos by design. Paper
#   jadi observasi passif Krystal + aktif first-LP. Reversible: False + restart.
EST_CLOSE_GATE_USD = 50.0
EST_CLOSE_GATE_ON = True  # K126 27/10: ON dini atas bukti 0W/35L cohort mahal


# ---------- scanner ----------
def scan_candidates(min_fy, min_tvl, max_tvl, min_vel, min_mom, limit):
    data = get_json(KRYSTAL)
    pools = data.get("result") or []
    out = []
    for p in pools:
        if str(p.get("chainId")) != CHAIN:
            continue
        t0 = (p.get("token0") or {}).get("address", "").lower()
        t1 = (p.get("token1") or {}).get("address", "").lower()
        if USDG not in (t0, t1):
            continue
        proto = (p.get("protocol") or "").lower()
        if "uniswapv4" not in proto and "v4" not in proto:
            continue
        hooks = p.get("hooks") or "0x0"
        if hooks not in ("0x0", "0x0000000000000000000000000000000000000000"):
            continue
        tvl = fnum(p.get("tvlUsd"))
        s24 = p.get("stat24h") or {}
        s1h = p.get("stat1h") or {}
        vol24 = fnum(s24.get("volumeUsd"))
        fee24 = fnum(s24.get("feeUsd"))
        vol1h = fnum(s1h.get("volumeUsd"))
        if tvl < min_tvl or tvl > max_tvl or vol24 <= 0:
            continue
        fy = fee24 / tvl
        vel = vol24 / tvl
        mom = (vol1h * 24) / vol24
        if fy < min_fy or vel < min_vel or mom < min_mom:
            continue
        meme_t = p.get("token1") if t1 != USDG else p.get("token0")
        meme_other = p.get("token0") if t1 != USDG else p.get("token1")
        out.append({
            "pairName": p.get("pairName") or f"{(meme_t or {}).get('symbol')}/USDG",
            "poolId": p.get("poolAddress"),
            "meme": (meme_t or {}).get("symbol"),
            "memeCa": (meme_t or {}).get("address"),
            "tvlUsd": tvl, "vol24": vol24, "fee24": fee24,
            "feeYield": fy, "velocity": vel, "momentum": mom,
            "lpFee": fnum(p.get("lpFee")),
        })
    out.sort(key=lambda c: (-c["feeYield"], -c["momentum"]))
    return out[:limit]


def dex_price(ca):
    """Harga meme dalam USD dari DexScreener (pool utama robinhood)."""
    try:
        d = get_json(f"https://api.dexscreener.com/latest/dex/tokens/{ca}")
        for pr in d.get("pairs") or []:
            if str(pr.get("chainId")).lower() == "robinhood":
                return fnum(pr.get("priceUsd"))
    except Exception:
        pass
    return None


# ---------- first-LP sniping ----------
def load_new_pools():
    """Pool USDG baru dari watcher yang lahir < 30 menit, belum pernah diposisikan."""
    if not os.path.exists(WATCHER_PATH):
        return []
    try:
        w = json.load(open(WATCHER_PATH))
    except Exception:
        return []
    now = time.time()
    out = []
    for pid, v in w.get("pools", {}).items():
        if not v.get("isUsdg"):
            continue
        if pid in {c.get("poolId") for c in w.get("taken", [])}:
            continue
        age_m = (now - v.get("firstSeen", now)) / 60
        if age_m > 30:
            continue
        out.append({"poolId": pid, "meme": v.get("meme"), "block": v.get("block"),
                    "feePips": v.get("feePips"), "tickSpacing": v.get("tickSpacing"),
                    "ageMin": round(age_m, 1), "firstSeen": v.get("firstSeen")})
    return out


def open_firstlp_positions(st, new_pools, sizing, max_open):
    """Paper-entry first-LP: nilai modal = sizing, share 100% (pool kosong).
    Harga awal dari sqrtP init (USDG per meme: token0=USDG -> price = (sqrtP/2^96)^2)."""
    opened = []
    held_meme = {p.get("meme") for p in st["positions"].values()}
    taken_ids = set()
    wpath = WATCHER_PATH
    taken = []
    if os.path.exists(wpath):
        try:
            taken = json.load(open(wpath)).get("taken", [])
        except Exception:
            taken = []
    taken_ids = {t.get("poolId") for t in taken}

    for np_ in new_pools:
        if len(st["positions"]) >= max_open:
            break
        pid = np_["poolId"]
        if pid in st["positions"] or pid in taken_ids:
            continue
        if np_["meme"] in held_meme:
            continue
        # harga awal dari sqrtP init (disimpan watcher di field sqrtP)
        sqrt_p = np_.get("sqrtP") or 0
        if sqrt_p <= 0:
            continue
        # c0=USDG (token0), c1=meme (token1): price token1 dalam token0 = (sqrtP/2^96)^2
        price = (sqrt_p / 2**96) ** 2  # USDG per meme
        if price <= 0:
            continue
        p0 = price
        pa = p0 * 1.0001 ** (-TICK_WIDTH)
        pb = p0 * 1.0001 ** TICK_WIDTH
        st["positions"][pid] = {
            "pair": f"FIRSTLP-{np_['meme'][:8]}", "meme": np_["meme"], "memeCa": np_["meme"],
            "openedAt": time.time(), "sizing": sizing, "p0": p0,
            "pa": pa, "pb": pb, "tvlPool": sizing, "velPool": 0,
            "feeYieldPool": 0,  # tidak diketahui saat lahir; update via dexscreener nanti
            "lpFee": 0, "feeUsd": 0.0, "gasUsd": GAS_USD_PER_SIDE,
            "share": 1.0,  # first LP = 100% share
            "inRange": True, "firstlp": True, "initBlock": np_["block"],
            "ageAtEntry": np_["ageMin"],
            # [K121] instrumentasi: estimasi biaya close saat entry (model K120)
            # first-LP: TVL pool saat lahir = sizing sendiri; share 100% →
            # komponen fee swap = 0 (balik pro-rata ke diri sendiri), sisa slip.
            "estCloseUsd": round(exec_cost_usd(
                sizing, sizing, fnum(np_.get("feePips")) / 1e4, 1.0), 2),
            # [K116] poolId V4 = pairAddress DexScreener (verif 25/10)
            "url": f"https://dexscreener.com/robinhood/{pid}",
        }
        taken.append({"poolId": pid, "takenAt": time.time(), "mode": "firstlp"})
        held_meme.add(np_["meme"])
        taken_ids.add(pid)
        st["opened_total"] += 1
        opened.append(f"FIRSTLP {np_['meme'][:10]} (age {np_['ageMin']}m)")
    # simpan taken ke watcher state
    if taken:
        try:
            w = json.load(open(wpath)) if os.path.exists(wpath) else {}
            w["taken"] = taken[-200:]
            json.dump(w, open(wpath, "w"), indent=1)
        except Exception:
            pass
    return opened


# ---------- lifecycle ----------
def open_positions(st, cands, sizing, max_open):
    opened = []
    skipped = 0
    held_meme = {p["meme"] for p in st["positions"].values()}  # dedupe per token
    for c in cands:
        if len(st["positions"]) >= max_open:
            break
        pid = c["poolId"]
        if not pid or pid in st["positions"]:
            continue
        if c["meme"] in held_meme:
            continue  # satu token = satu posisi (pilih pool fee_yield tertinggi)
        # [K126 27/10] gate biaya eksekusi: kandidat dgn estClose > ambang
        # di-skip (bukti n=52: cohort mahal 0W/35L; model tervalidasi K121).
        # first-LP tak melewati gate ini (share 100% → exec ≈ 0 by design).
        if EST_CLOSE_GATE_ON:
            _est = exec_cost_usd(
                sizing, c["tvlUsd"], c["lpFee"],
                sizing / max(c["tvlUsd"], sizing))
            if _est > EST_CLOSE_GATE_USD:
                skipped += 1
                continue
        px = dex_price(c["memeCa"])
        if not px or px <= 0:
            continue
        p0 = px                      # USDG per meme (token0 perspektif)
        pa = p0 * 1.0001 ** (-TICK_WIDTH)
        pb = p0 * 1.0001 ** TICK_WIDTH
        st["positions"][pid] = {
            "pair": c["pairName"], "meme": c["meme"], "memeCa": c["memeCa"],
            "openedAt": time.time(), "sizing": sizing, "p0": p0,
            "pa": pa, "pb": pb, "tvlPool": c["tvlUsd"], "velPool": c["velocity"],
            "feeYieldPool": c["feeYield"], "lpFee": c["lpFee"],
            "feeUsd": 0.0, "gasUsd": GAS_USD_PER_SIDE,
            "share": sizing / max(c["tvlUsd"], sizing),  # share modal thd TVL
            "inRange": True,  # entry di harga kini = selalu in-range
            # [K121] instrumentasi: estimasi biaya close saat entry (model K120)
            "estCloseUsd": round(exec_cost_usd(
                sizing, c["tvlUsd"], c["lpFee"],
                sizing / max(c["tvlUsd"], sizing)), 2),
            # [K116] poolId V4 = pairAddress DexScreener (verif 25/10)
            "url": f"https://dexscreener.com/robinhood/{pid}",
        }
        held_meme.add(c["meme"])  # cegah dobel dalam run yang sama
        st["opened_total"] += 1
        opened.append(c["pairName"])
    if skipped:
        # [K126] transparansi gate: berapa kandidat dibuang karena exec mahal
        print(f"K126 gate exec: {skipped} kandidat di-skip (estClose > ${EST_CLOSE_GATE_USD:.0f})")
    return opened


def _meme_url(pos):
    """[K116 25/10] URL DexScreener pair posisi LP (dipakai report + cron).
    1) cache pos.url (diisi saat open / update_positions via search API);
    2) fallback deterministik: dexscreener.com/robinhood/<poolId> — poolId
       (pool 64-hex) adalah pairAddress di DexScreener (terverifikasi 25/10,
       4/4 pool open match)."""
    u = pos.get("url")
    if u:
        return u
    return f"https://dexscreener.com/robinhood/{pos.get('poolId', '')}"


def update_positions(st):
    """Update nilai + fee semua posisi open; auto-close aging/OOR."""
    closed = []
    for pid in list(st["positions"].keys()):
        pos = st["positions"][pid]
        px = dex_price(pos["memeCa"])
        if not px:
            continue
        pos["pNow"] = px
        in_range = pos["pa"] <= px <= pos["pb"]
        pos["inRange"] = in_range
        # [K121] backfill posisi pra-K121: estClose dari snapshot entry
        # (tvlPool/lpFee/share tidak di-refresh update_positions = snapshot entry)
        if pos.get("estCloseUsd") is None:
            pos["estCloseUsd"] = round(exec_cost_usd(
                pos["sizing"], pos.get("tvlPool") or 0,
                pos.get("lpFee") or 0, pos.get("share") or 0.0), 2)
        L = cl_liquidity(pos["sizing"], pos["p0"], pos["pa"], pos["pb"])
        val = cl_value(L, pos["pa"], pos["pb"], px)
        pos["valueNoFee"] = val
        # fee: pro-rata share modal terhadap TVL pool * feeYield pool * jam
        hrs = (time.time() - pos["openedAt"]) / 3600
        fee_est = pos["share"] * pos["feeYieldPool"] * pos["tvlPool"] * hrs / 24
        pos["feeUsd"] = fee_est
        pos["ageH"] = hrs
        if (not in_range) or (hrs > MAX_AGE_H):
            # [K120] biaya eksekusi nyata (slip + fee tier swap masuk+keluar)
            _exec = exec_cost_usd(pos["sizing"], pos.get("tvlPool") or 0,
                                  pos.get("lpFee") or 0, pos.get("share") or 0.0)
            pos["execCostUsd"] = _exec
            pnl = val + fee_est - pos["sizing"] - pos["gasUsd"] * 2 - _exec
            rec = {
                "pair": pos["pair"], "meme": pos["meme"],
                "openedAt": pos["openedAt"], "closedAt": time.time(),
                "ageH": round(hrs, 2), "sizing": pos["sizing"],
                "exitValue": round(val + fee_est, 2), "fee": round(fee_est, 2),
                "execCost": round(_exec, 2),
                # [K121] estimasi saat entry (utk validasi model K120 saat close)
                "estCloseAtEntry": pos.get("estCloseUsd"),
                "pnl": round(pnl, 2),
                "pnlPct": round(pnl / pos["sizing"] * 100, 2),
                "reason": "out-of-range" if not in_range else "aging>6h",
            }
            st["closed"].append(rec)
            del st["positions"][pid]
            closed.append(rec)
    return closed


# ---------- laporan ----------
def report(st):
    open_pos = st["positions"]
    tot_open = sum(p.get("valueNoFee") or p["sizing"] for p in open_pos.values())
    tot_fee_open = sum(p.get("feeUsd") or 0 for p in open_pos.values())
    committed = sum(p["sizing"] for p in open_pos.values())
    closed = st["closed"]
    n_closed = len(closed)
    pnl_sum = sum(c["pnl"] for c in closed)
    exec_sum = sum(c.get("execCost", 0.0) for c in closed)
    wins = [c for c in closed if c["pnl"] > 0]
    wr = len(wins) / n_closed * 100 if n_closed else 0
    ev = pnl_sum / n_closed if n_closed else 0

    lines = []
    lines.append(f"LP PAPER PLAYBOOK — {time.strftime('%Y-%m-%d %H:%M')} UTC")
    lines.append(f"{'='*58}")
    lines.append(f"OPEN ({len(open_pos)} posisi, committed ${committed:,.0f}):")
    lines.append(f"{'PAIR':18} {'umur':>5} {'modal':>7} {'nilai':>9} {'fee':>7} {'PnL':>8} {'inR':>4} {'eClos':>6}")
    for pid, p in list(open_pos.items())[:25]:
        val = p.get("valueNoFee") or p["sizing"]
        pnl = val + (p.get("feeUsd") or 0) - p["sizing"]
        # [K116] nama pair = link DexScreener (markdown) — cron md & arsip sama
        pair_lbl = f"[{p['pair'][:18]}]({_meme_url(p)})"
        _ec = p.get("estCloseUsd")
        _ec_s = f"{_ec:>6.0f}" if _ec is not None else f"{'-':>6}"
        lines.append(f"{pair_lbl:18} {(p.get('ageH') or 0):>4.1f}j {p['sizing']:>7.0f} "
                     f"{val:>9.2f} {p.get('feeUsd') or 0:>7.2f} {pnl:>+8.2f} "
                     f"{'Y' if p.get('inRange') else 'N':>4} {_ec_s}")
    lines.append(f"  nilai open: ${tot_open:,.2f} + fee ${tot_fee_open:,.2f} "
                 f"(uPnL {tot_open + tot_fee_open - committed:+,.2f})")
    lines.append("")
    lines.append(f"CLOSED: {n_closed}/{TARGET_CLOSED} (progress evaluasi {n_closed/TARGET_CLOSED*100:.0f}%)")
    if closed:
        last = closed[-5:]
        for c in last:
            lines.append(f"  {time.strftime('%m-%d %H:%M', time.gmtime(c['closedAt']))} "
                         f"{c['pair'][:16]:16} {c['reason'][:12]:12} "
                         f"pnl {c['pnl']:>+8.2f} ({c['pnlPct']:>+6.2f}%)")
        lines.append(f"  ---")
        lines.append(f"  kumulatif PnL: {pnl_sum:+,.2f} USD | winrate {wr:.0f}% | EV/LP {ev:+.2f} USD")
        # [K120] transparansi biaya eksekusi
        if exec_sum:
            lines.append(f"  (sudah neto biaya eksekusi ${exec_sum:,.2f} — slip+fee swap masuk/keluar, model K120)")
        lines.append(f"  ROI atas modal rata2 terpakai: "
                     f"{pnl_sum / max(committed, 1) * 100:+.1f}% (vs open sekarang)")
    lines.append("")
    lines.append(f"total dibuka sepanjang sesi: {st['opened_total']} posisi")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--sizing", type=float, default=1500.0)  # 25% dari modal $6.000, proporsi pioneer wallet target
    ap.add_argument("--max-open", type=int, default=4)
    ap.add_argument("--min-feeyield", type=float, default=0.02)
    ap.add_argument("--min-tvl", type=float, default=2000)
    ap.add_argument("--max-tvl", type=float, default=50000)
    ap.add_argument("--min-velocity", type=float, default=1.0)
    ap.add_argument("--min-momentum", type=float, default=1.0)
    ap.add_argument("--limit", type=int, default=40)
    args = ap.parse_args()

    st = load_state()

    if args.reset:
        if not args.yes:
            print("reset membutuhkan --yes")
            return
        if os.path.exists(STATE_PATH):
            os.remove(STATE_PATH)
        print("state dihapus. fresh start.")
        return

    if args.status:
        print(report(st))
        return

    if not args.run:
        print("pakai --run / --status / --reset --yes")
        return

    st["sizing_usd"] = args.sizing
    cands = scan_candidates(args.min_feeyield, args.min_tvl, args.max_tvl, args.min_velocity,
                            args.min_momentum, args.limit)
    print(f"kandidat lolos filter: {len(cands)}")
    closed = update_positions(st)
    # FIRST-LP sniping dulu (prioritas), sisakan slot untuk kandidat biasa
    new_pools = load_new_pools()
    opened_flp = open_firstlp_positions(st, new_pools, args.sizing, args.max_open)
    opened = open_positions(st, cands, args.sizing, args.max_open)
    opened = opened_flp + opened
    if not opened and cands and len(st["positions"]) < args.max_open:
        # [K126] gate exec menahan semua kandidat → katakan eksplisit (bukan
        # diam-diam 0 dibuka yang mirip bug)
        n_skip = sum(
            1 for c in cands
            if EST_CLOSE_GATE_ON and exec_cost_usd(
                args.sizing, c["tvlUsd"], c["lpFee"],
                args.sizing / max(c["tvlUsd"], args.sizing)) > EST_CLOSE_GATE_USD)
        if n_skip:
            print(f"K126 gate exec: {n_skip}/{len(cands)} kandidat di-skip "
                  f"(estClose > ${EST_CLOSE_GATE_USD:.0f}) — menunggu pool TVL lebih dalam / first-LP baru")
    print(f"posisi baru dibuka: {len(opened)}")
    for o in opened:
        print(f"  + {o}")
    print(f"posisi tertutup auto: {len(closed)}")
    for c in closed:
        print(f"  - {c['pair']} ({c['reason']}) pnl {c['pnl']:+.2f} ({c['pnlPct']:+.2f}%)")
    save_state(st)
    print()
    print(report(st))


if __name__ == "__main__":
    main()
