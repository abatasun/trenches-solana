# -*- coding: utf-8 -*-
"""Cek wiring C4: depth_reader aktif? (READ-ONLY, tanpa tulis state)."""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from regime import config, shadow_onchain as so

cfg = config.RegimeConfig()
sh = so.build_default_sampler(cfg)
print("depth_enabled(cfg):", getattr(cfg, "shadow_depth_enabled", None))
print("depth_reader aktif:", sh.depth_reader is not None)

rec = None
for line in (REPO / "logs/regime_onchain_shadow.jsonl").read_text(encoding="utf-8").splitlines()[-40:]:
    d = json.loads(line)
    if d.get("pool") and d.get("px_onchain"):
        rec = d
print("rec terpakai:", rec.get("symbol"), rec.get("kind"), str(rec.get("pool"))[:26])
out = sh.depth_reader(rec.get("token"), None, rec)
print(json.dumps({k: str(v)[:40] for k, v in out.items()}, indent=1))
