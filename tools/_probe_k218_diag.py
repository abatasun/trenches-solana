# K218 diag: cari exception yang ditelan observe() — patch _score/_whale_flags dgn wrapper
import json, glob, importlib.util, types, time, traceback

spec = importlib.util.spec_from_file_location("ges", "src/regime/gpt_entry_shadow.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

# wrapper: bungkus semua fungsi utama agar exception tercetak, bukan ditelan
for fname in ("_score", "_whale_flags", "_vr_snapshot", "_atr14"):
    fn = getattr(m, fname)
    def mk(f, name):
        def w(*a, **k):
            try:
                return f(*a, **k)
            except Exception:
                print(f"EXC di {name}:")
                traceback.print_exc()
                raise
        return w
    setattr(m, fname, mk(fn, fname))

# monkeypatch _load_state supaya tidak baca state file (kosong)
m._LOADED = True

cfg = types.SimpleNamespace(gpt_entry_shadow_enabled=True, network="solana")
for p in glob.glob("logs/regime_state/*.json"):
    d = json.load(open(p, encoding="utf-8"))
    bars = d.get("bars_4h") or []
    if len(bars) >= 16:
        break
print("pakai", p, "bars n=", len(bars))
st = types.SimpleNamespace(bars_4h=bars, liquidity_usd=50000.0, _adx_holders_delta=0.5)
m._write = lambda row: print("WRITE:", row.get("event"))
m._tg_send = lambda t: None
m._save_state = lambda: print("SAVE_STATE dipanggil")
m.reset()
try:
    m.observe(cfg, st, "2YAfPhCrGSW82Ra33", "2YAfPhCr", 0.00004, ts=time.time())
    print("observe selesai; _STATE:", len(m._STATE), "_OPEN:", len(m._OPEN))
except Exception:
    traceback.print_exc()
