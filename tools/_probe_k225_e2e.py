# K225 probe v2: verifikasi alur final (register_candidate + RR dinamis + konsumsi kandidat)
import json, glob, importlib.util, types, time, sys

sys.path.insert(0, "src")

spec_vw = importlib.util.spec_from_file_location("vol_windows", "src/regime/vol_windows.py")
vw = importlib.util.module_from_spec(spec_vw)
spec_vw.loader.exec_module(vw)

spec_ge = importlib.util.spec_from_file_location("gpt_entry_shadow", "src/regime/gpt_entry_shadow.py")
ge = importlib.util.module_from_spec(spec_ge)
spec_ge.loader.exec_module(ge)
ge._write = lambda row: print("  K218-WRITE:", row.get("event"), "| engine:", row.get("engine"), "| score:", row.get("score"), "| cov:", row.get("cov"))
ge._tg_send = lambda t: None
ge._save_state = lambda: None
ge.reset()

cands = []
for p in glob.glob("logs/regime_state/*.json"):
    d = json.load(open(p, encoding="utf-8"))
    bars = d.get("bars_4h") or []
    if len(bars) >= 16:
        cands.append((p, bars))
p, bars = cands[0]

st = types.SimpleNamespace(bars_4h=bars, liquidity_usd=50000.0,
                           _adx_holders_delta=0.5, _live_px=None)
cfg = types.SimpleNamespace(
    gpt_entry_shadow_enabled=True, k225_scan_hook=True,
    k225_pool_cap=6, k225_liq_min_usd=20_000.0, network="solana")

def scan_token(st, token16, sym, full, regime):
    px = st._live_px or st.bars_4h[-1][4]
    hi3 = max(b[2] for b in st.bars_4h[-4:-1])
    breakout = bool(px >= hi3)
    liq_ok = (st.liquidity_usd is None) or (st.liquidity_usd >= cfg.k225_liq_min_usd)
    hd_ok = (st._adx_holders_delta is None) or (st._adx_holders_delta > 0)
    print(f"[{sym}] pre-filter: breakout={breakout} liq_ok={liq_ok} hd_ok={hd_ok}")
    if breakout and liq_ok and hd_ok:
        n = vw.register_candidate(token16, token_full=full, symbol=sym,
                                  regime=regime, cap=cfg.k225_pool_cap)
        print(f"  → register_candidate (pool n={n})")
        ge.observe(cfg, st, token16, sym, px, holders_delta=st._adx_holders_delta)

# 1) token netral
scan_token(st, "2YAfPhCrGSW82Ra3", "2YAfPhCr", "FULLADDR2YAfPhCrGSW82Ra3aaaaaa", "DEAD")
# 2) breakout dipaksa
st._live_px = max(b[2] for b in st.bars_4h[-4:-1]) * 1.02
scan_token(st, "2YAfPhCrGSW82Ra3", "2YAfPhCr", "FULLADDR2YAfPhCrGSW82Ra3aaaaaa", "C_POSTPUMP")

# 3) FIFO overflow
for i in range(6):
    vw.register_candidate(f"TOKEN{i:02d}0000000000", token_full=f"FULL{i:02d}" + "0"*38,
                          symbol=f"T{i:02d}", regime="C_POSTPUMP", cap=6)
n = vw.register_candidate("TOKENXX0000000000", token_full="FULLXX" + "0"*36,
                          symbol="TXX", regime="C_POSTPUMP", cap=6)
print("pool:", vw._CAND_POOL)
assert len(vw._CAND_POOL) == 6 and n == 6, "cap bocor!"
print("FIFO OK (cap 6 dijaga, meta terbuang utk yang keluar:", "TOKEN0000000000" not in vw._CAND_META, ")")

# 4) RR dinamis: 3 posisi open + cap 6 → max 3 kandidat ikut rotasi
picks = [str(vw.pick_round_robin(["LIVEPOS00000001", "LIVEPOS00000002", "LIVEPOS00000003"]))[:8] for _ in range(12)]
print("RR dgn 3 posisi:", picks)
uniq = set(picks)
assert all(p in {"LIVEPOS0", "TOKEN010", "TOKEN020", "TOKEN030"} for p in uniq), f"bocor: {uniq}"
print("budget dinamis OK (token04/05/XX tak ikut rotasi saat posisi penuh)")

# 5) konsumsi kandidat: observe_candidate_tick utk token di pool (cache fetch akan gagal offline — fail-open)
vw.observe_candidate_tick(cfg, "TOKEN010000000000")
print("observe_candidate_tick OK (fail-open tanpa jaringan)")

# 6) RR pool kosong
print("pool kosong dgn posisi:", str(vw.pick_round_robin(["LIVEPOS1"]))[:10], "| tanpa apa pun:", vw.pick_round_robin([]))
print("PROBE v2 SELESAI")
