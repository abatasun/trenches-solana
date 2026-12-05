# K218 diag 2: settrace untuk temukan baris return-early observe()
import json, glob, importlib.util, types, time, sys

spec = importlib.util.spec_from_file_location("ges", "src/regime/gpt_entry_shadow.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

cfg = types.SimpleNamespace(gpt_entry_shadow_enabled=True, network="solana")
for p in glob.glob("logs/regime_state/*.json"):
    d = json.load(open(p, encoding="utf-8"))
    bars = d.get("bars_4h") or []
    if len(bars) >= 16:
        break
st = types.SimpleNamespace(bars_4h=bars, liquidity_usd=50000.0, _adx_holders_delta=0.5)
m._write = lambda row: print("WRITE:", row.get("event"))
m._tg_send = lambda t: None
m.reset()

TARGET_FILE = m.__file__
returns = []

def tracer(frame, event, arg):
    if frame.f_code.co_filename != TARGET_FILE:
        return None
    if event == "return":
        returns.append((frame.f_code.co_name, frame.f_lineno, arg))
    return tracer

sys.settrace(tracer)
m.observe(cfg, st, "2YAfPhCrGSW82Ra33", "2YAfPhCr", 0.00004, ts=time.time())
sys.settrace(None)
print("RETURNS:", returns)
src = open(TARGET_FILE, encoding="utf-8").read().splitlines()
for name, line, arg in returns:
    if name == "observe":
        print(f"observe keluar di line {line}: {src[line-1].strip()[:90]}")
