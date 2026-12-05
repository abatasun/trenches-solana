
"""Unit test K91+K92 — D quality gate (vol_ratio<1.0 / jam malam 22-07 WIB)
+ C night gate (22-07 WIB). Mock-free: gate = pure function, diekstrak dari
engine source (pola test_k90). Jam machine = WIB (terverifikasi 28/09)."""
import re

src = open(r"D:/bots/trenches-playbook-bot/src/regime/engine.py", encoding="utf-8").read()
ns = {}

class Event:
    def __init__(self, kind, price=0.0, usd=0.0, regime="", msg=""):
        self.kind, self.price, self.usd, self.regime, self.msg = kind, price, usd, regime, msg
ns["Event"] = Event
ns["time"] = __import__("time")

# D_MIN_VOL_RATIO / D_NIGHT_* constants
for name in ("D_MIN_VOL_RATIO", "D_NIGHT_START_H", "D_NIGHT_END_H"):
    m = re.search(rf"^{name}\s*=\s*([0-9.]+)", src, re.M)
    assert m, f"{name} not found"
    ns[name] = float(m.group(1)) if "." in m.group(1) else int(m.group(1))

m = re.search(r"^K91_ENABLED\s*=\s*(True|False)", src, re.M)
assert m, "K91_ENABLED tidak ditemukan di engine"
ns["K91_ENABLED"] = (m.group(1) == "True")

# [K111 24/10] master switch night gate dari source
m = re.search(r"^C_NIGHT_ENABLED\s*=\s*(True|False)", src, re.M)
assert m, "C_NIGHT_ENABLED tidak ditemukan di engine"
ns["C_NIGHT_ENABLED"] = (m.group(1) == "True")

m = re.search(r"def _apply_d_quality_gate.*?\n(?=def )", src, re.S)
assert m, "K91 gate not found"
exec(m.group(0), ns)
g91 = ns["_apply_d_quality_gate"]

m = re.search(r"def _apply_c_night_gate.*?\n(?=def )", src, re.S)
assert m, "K92 gate not found"
exec(m.group(0), ns)
g92 = ns["_apply_c_night_gate"]

h_now = __import__("time").localtime().tm_hour
is_night = (h_now >= ns["D_NIGHT_START_H"] or h_now < ns["D_NIGHT_END_H"])

def buy(regime="D_MIGRATED"):
    return Event(kind="BUY", price=1.0, usd=1000, regime=regime)

# ---- K91 ----
# 1. KEADAAN LIVE: bila K91_ENABLED=False (08/10) -> semua BUY D lolos
if not ns["K91_ENABLED"]:
    for _vr in (0.2, 0.8, None, 1.5):
        assert g91(buy(), _vr).kind == "BUY", _vr
    print("  K91: DIMATIKAN di source -> pass-through diverifikasi (4 kasus)")
# 2. LOGIKA gate tetap diuji (saklar dinyalakan lokal) supaya tidak membusuk
ns["K91_ENABLED"] = True
# non-D pass-through (C tak tersentuh K91)
assert g91(buy("C_POSTPUMP"), 0.5).kind == "BUY"
# vol lemah -> NOTE
r = g91(buy(), 0.8)
assert r.kind == "NOTE" and "vol_ratio" in r.msg, r.msg
# vol kuat -> lanjut ke cek jam (hasil tergantung jam sekarang)
r = g91(buy(), 1.5)
assert (r.kind == "NOTE") == is_night, (r.kind, h_now)
# fail-open vol=None -> lanjut ke cek jam
r = g91(buy(), None)
assert (r.kind == "NOTE") == is_night, (r.kind, h_now)
# SELL pass-through
assert g91(Event(kind="SELL", regime="D_MIGRATED"), 0.1).kind == "SELL"
ns["K91_ENABLED"] = False

# ---- K92 ----
# 5b. KEADAAN LIVE K111: C_NIGHT_ENABLED=False → no-op utk C & regime lain
if not ns["C_NIGHT_ENABLED"]:
    assert g92(buy("C_POSTPUMP")).kind == "BUY"
    assert g92(buy("D_MIGRATED")).kind == "BUY"
    print("  K111: night gate DIMATIKAN -> pass-through diverifikasi (2 kasus)")
# 6. non-C pass-through (logika, saklar lokal ON)
ns["C_NIGHT_ENABLED"] = True
assert g92(buy("D_MIGRATED")).kind == "BUY"
# 7. C BUY -> blok saat malam, lolos saat siang
r = g92(buy("C_POSTPUMP"))
assert (r.kind == "NOTE" and "night gate" in r.msg) if is_night else (r.kind == "BUY")
# 7b. K109: all_regimes=True → D juga diblok saat malam
if is_night:
    r = g92(buy("D_MIGRATED"), all_regimes=True)
    assert r.kind == "NOTE" and "night gate" in r.msg, r.msg
else:
    assert g92(buy("D_MIGRATED"), all_regimes=True).kind == "BUY"
# 8. SELL pass-through
assert g92(Event(kind="SELL", regime="C_POSTPUMP")).kind == "SELL"
# (ns ini module-lokal per test — tidak perlu restore manual)

print(f"PASS: 8 assertions K91/K92 gates (jam mesin {h_now:02d}:xx, night={is_night}, "
      f"K91_ENABLED={ns['K91_ENABLED']})")
